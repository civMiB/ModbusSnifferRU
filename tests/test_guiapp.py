import pytest
from unittest.mock import MagicMock
from modbus_sniffer.gui import GUIApp, AutoResizeTable, AdvancedAlignDelegate
from PyQt6.QtCore import Qt


@pytest.fixture
def app_instance(qtbot):
    app = GUIApp()
    qtbot.addWidget(app)
    return app


def test_default_state(app_instance):
    assert app_instance.start_btn.isEnabled()
    assert not app_instance.stop_btn.isEnabled()
    # порт по умолчанию: либо пусто (нет портов), либо первый обнаруженный
    if app_instance.port_input.count() > 0:
        assert app_instance.port_input.currentIndex() == 0
    else:
        assert app_instance.port_input.currentText() == ""


def test_log_window_updates(app_instance, qtbot):
    test_log = "Мастер: Sending request"
    qtbot.wait(100)
    app_instance.update_log_window(test_log)
    # master request is buffered until its fate is known
    app_instance._flush_pending(unanswered=False)

    assert "Мастер" in app_instance.log_window.toPlainText()


def test_add_parsed_data_new_entry(app_instance):
    example_frame = {
        "timestamp": "2024-01-01T12:00:00",
        "function": 3,
        "function_name": "Read Holding Registers",
        "message_type": "response",
        "slave_id": 1,
        "data_address": 100,
        "data_qty": 2,
        "byte_cnt": 4,
        "data": [4660, 22136],
        "exception_code": None,
        "read_address": None,
        "read_quantity": None,
        "write_address": None,
        "write_quantity": None,
    }

    app_instance.add_parsed_data(example_frame)
    assert len(app_instance.data_dict) == 1
    assert app_instance.table.rowCount() == 1


def test_refresh_serial_ports(monkeypatch, app_instance):
    # simulate two ports returned, including a windows style path
    class FakePort:
        def __init__(self, loc):
            self._loc = loc
        def systemLocation(self):
            return self._loc
    monkeypatch.setattr(
        "modbus_sniffer.gui.QSerialPortInfo.availablePorts",
        lambda: [FakePort("/dev/tty1"), FakePort("\\\\.\\COM3")],
    )
    import platform
    monkeypatch.setattr(platform, "system", lambda: "Windows")
    # call showPopup which triggers refresh
    app_instance.port_input.showPopup()
    # should contain cleaned names
    assert "COM3" in [app_instance.port_input.itemText(i) for i in range(app_instance.port_input.count())]


def test_refresh_serial_ports_non_windows(monkeypatch, app_instance):
    class FakePort:
        def __init__(self, loc):
            self._loc = loc
        def systemLocation(self):
            return self._loc
    monkeypatch.setattr(
        "modbus_sniffer.gui.QSerialPortInfo.availablePorts",
        lambda: [FakePort("/dev/tty2")],
    )
    import platform
    monkeypatch.setattr(platform, "system", lambda: "Linux")
    app_instance.port_input.showPopup()
    assert "/dev/tty2" in [app_instance.port_input.itemText(i) for i in range(app_instance.port_input.count())]


def test_update_log_window_coloring(app_instance):
    # fixed colors: request light blue, reply blue, no alternation
    app_instance.last_master = None
    app_instance.last_ok_color = "blue"
    app_instance.update_log_window("Мастер test")
    app_instance._flush_pending(unanswered=False)
    html = app_instance.log_window.toHtml().lower()
    assert "#222cf5" in html  # request: blue
    app_instance.update_log_window("Слейв test")
    html = app_instance.log_window.toHtml().lower()
    assert "#03b039" in html  # reply: green
    # no green alternation
    assert app_instance.last_ok_color == "blue"


def test_unanswered_master_is_red(app_instance):
    """A master request with no slave reply must be shown in red itself."""
    app_instance.last_ok_color = "blue"
    # request 1 gets an answer -> normal pair color
    app_instance.update_log_window("Мастер запрос 1")
    app_instance.update_log_window("Слейв ответ 1")
    # request 2 gets NO answer: red appears only when the next master line arrives
    app_instance.update_log_window("Мастер запрос 2")
    app_instance.update_log_window("Мастер запрос 3")

    html = app_instance.log_window.toHtml().lower()
    assert "Мастер запрос 2" in app_instance.log_window.toPlainText()
    assert "#f51e00" in html  # pastel red applied to the unanswered request
    # the next request is buffered (not yet printed, definitely not red)
    assert app_instance.pending_master == "Мастер запрос 3"
    assert "Мастер запрос 3" not in app_instance.log_window.toPlainText()


def test_friendly_error_messages(app_instance):
    """Ошибки открытия порта переводятся в человекочитаемые сообщения."""
    import serial
    from types import SimpleNamespace
    from modbus_sniffer.gui import SnifferWorker
    # заглушка: метод использует только self.port
    w = SimpleNamespace(port="COM6")
    # занятый порт
    e1 = serial.SerialException(
        "could not open port 'COM6': PermissionError(13, 'Отказано в доступе.', None, 5)"
    )
    msg = SnifferWorker._friendly_error(w, e1)
    assert "занят другой программой" in msg
    assert "COM6" in msg
    assert "Закройте" not in msg and "Старт ещё раз" not in msg
    # порт не найден
    e2 = serial.SerialException(
        "could not open port 'COM99': FileNotFoundError(2, 'The system cannot find the file specified.', None, 2)"
    )
    msg2 = SnifferWorker._friendly_error(w, e2)
    assert "не найден" in msg2
    # прочая ошибка
    e3 = serial.SerialException("some weird failure")
    assert "Не удалось открыть порт" in SnifferWorker._friendly_error(w, e3)
    # постороннее исключение
    assert "Ошибка сниффера" in SnifferWorker._friendly_error(w, ValueError("x"))


def test_gui_log_handler_strips_ansi(app_instance):
    """GUI-лог: чистый текст, русские уровни, без ANSI-кодов."""
    import logging as _logging
    from modbus_sniffer.main_logger import GuiLogHandler
    out = []
    h = GuiLogHandler(callback=out.append)
    rec = _logging.LogRecord(
        "gui", _logging.ERROR, "f", 1,
        "\x1b[31mException in sniffer: could not open port 'COM6': PermissionError(13)\x1b[0m",
        None, None,
    )
    h.handle(rec)
    assert len(out) == 1
    assert "\x1b[" not in out[0]
    assert "[ОШИБКА]" in out[0]
    assert "PermissionError" in out[0]


def test_error_line_is_red_bold(app_instance):
    app_instance.update_log_window("[ОШИБКА] Порт COM6 занят другой программой.")
    html = app_instance.log_window.toHtml()
    assert "font-weight" in html  # жирный
    assert "#f51e00" in html.lower()  # красный


def test_raw_frame_colors_and_no_flush(app_instance):
    """Сырые кадры цветные по направлению и не сбрасывают буфер запроса."""
    app_instance.update_log_window("Мастер запрос 1")          # буферизован
    app_instance.update_log_window(
        "2026-11-24 09:00:00,001 [ИНФО] Сырой кадр (запрос): 01 03"
    )
    app_instance.update_log_window(
        "2026-11-24 09:00:00,002 [ИНФО] Сырой кадр (ответ): 01 03 04"
    )
    # сырые кадры не сбрасывают буфер: "Мастер запрос 1" ещё висит
    assert app_instance.pending_master == "Мастер запрос 1"
    assert "#f51e00" not in app_instance.log_window.toHtml().lower()  # ложного красного нет
    # после ответа блок печатается: запрос синим, сырой ответ зелёным
    app_instance.update_log_window("Слейв ответ 1")
    html = app_instance.log_window.toHtml().lower()
    assert "#222cf5" in html
    assert "#03b039" in html
    assert "#f51e00" not in html


def test_neutral_lines_explicit_black(app_instance):
    """После цветной строки нейтральный текст не наследует её цвет."""
    app_instance.update_log_window("Слейв зелёная строка")
    app_instance.update_log_window("Opening serial interface: порт COM6")
    html = app_instance.log_window.toHtml().lower()
    assert "color:#03b039" in html or "color: #03b039" in html
    assert "color:#000000" in html or "color:#000" in html or "color: black" in html


def test_block_order_master_raw_slave(app_instance):
    """Блок печатается в порядке: Мастер, сырой кадр ответа, Слейв."""
    app_instance.update_log_window("Мастер -> ID: 16, Адрес: 520")
    app_instance.update_log_window("[ИНФО] Сырой кадр (ответ): 10 03 08 1f 40")
    app_instance.update_log_window("Слейв -> ID: 16, Байт: 8")
    plain = app_instance.log_window.toPlainText().splitlines()
    plain = [l for l in plain if l.strip()]
    assert plain[-3].endswith("Мастер -> ID: 16, Адрес: 520")
    assert "Сырой кадр (ответ)" in plain[-2]
    assert "Слейв -> ID: 16" in plain[-1]


def test_output_mode_mapping(app_instance):
    """Радиокнопки режима маппятся в флаги raw/raw_only конфига."""
    # Декодирование
    app_instance.mode_decode.setChecked(True)
    assert app_instance.mode_group.checkedButton() is app_instance.mode_decode
    assert not app_instance.mode_decode_raw.isChecked()
    assert not app_instance.mode_raw_only.isChecked()
    # Декодирование + сырые кадры
    app_instance.mode_decode_raw.setChecked(True)
    assert app_instance.mode_group.checkedButton() is app_instance.mode_decode_raw
    assert not app_instance.mode_decode.isChecked()
    # Только сырые данные
    app_instance.mode_raw_only.setChecked(True)
    assert app_instance.mode_group.checkedButton() is app_instance.mode_raw_only
    assert not app_instance.mode_decode_raw.isChecked()
    # взаимная исключаемость: ровно одна активна
    active = [b for b in (app_instance.mode_decode, app_instance.mode_decode_raw,
                          app_instance.mode_raw_only) if b.isChecked()]
    assert len(active) == 1


def test_raw_only_disables_and_unchecks_csv_checkbox(app_instance):
    """В режиме «Только сырые кадры» чекбокс CSV недоступен и галочка снята."""
    app_instance.csv_checkbox.setChecked(True)  # включили CSV заранее
    app_instance.mode_decode_raw.setChecked(True)
    assert app_instance.csv_checkbox.isEnabled()
    assert app_instance.csv_checkbox.isChecked()  # декодирование — CSV живёт
    app_instance.mode_raw_only.setChecked(True)
    assert not app_instance.csv_checkbox.isEnabled()   # серый
    assert not app_instance.csv_checkbox.isChecked()   # галочка снята
    app_instance.mode_decode.setChecked(True)
    assert app_instance.csv_checkbox.isEnabled()       # снова доступен
    assert not app_instance.csv_checkbox.isChecked()   # но галочка не вернулась сама


def test_no_ports_shows_disabled_dash(app_instance, monkeypatch):
    """Без портов в списке — недоступный прочерк; Старт пишет ошибку, поток не создаётся."""
    monkeypatch.setattr(
        "modbus_sniffer.gui.QSerialPortInfo.availablePorts", lambda: []
    )
    app_instance.port_input.showPopup()  # обновит список
    assert app_instance.port_input.count() == 1
    assert app_instance.port_input.currentText() == "-"
    item = app_instance.port_input.model().item(0)
    assert not item.isEnabled()

    monkeypatch.setattr(
        "modbus_sniffer.gui.normalize_sniffer_config",
        lambda **kw: (_ for _ in ()).throw(AssertionError("не должен вызываться")),
    )
    app_instance.start_sniffer()
    assert app_instance.sniffer_thread is None  # поток не создан
    assert "COM-порты не обнаружены" in app_instance.log_window.toPlainText()


def test_stop_flushes_pending_master_as_red(app_instance):
    app_instance.update_log_window("Мастер последний")
    app_instance.stop_sniffer()
    html = app_instance.log_window.toHtml().lower()
    assert "Мастер последний" in app_instance.log_window.toPlainText()
    assert "#f51e00" in html


def test_update_parsed_data_various_types(app_instance):
    # list input
    app_instance.data_dict = {}
    frame1 = {"slave_id":1,"function":3,"data_qty":1,"data_address":0,"message_type":"req","exception_code":None,"timestamp":"t","function_name":"Read Holding Registers","byte_cnt":"","data":[]}
    frame2 = {"slave_id":2,"function":6,"data_qty":1,"data_address":0,"message_type":"req","exception_code":None,"timestamp":"t","function_name":"Write Single Register","byte_cnt":"","data":[]}
    app_instance.update_parsed_data([frame1, frame2])
    assert len(app_instance.data_dict) == 2
    # unknown type
    app_instance.log_window.clear()
    app_instance.update_parsed_data("not a dict")
    assert "Неожиданный тип данных" in app_instance.log_window.toPlainText()


def test_format_table_and_data_fields(app_instance):
    # fc 23 request with numeric values
    val = {
        "function": 23,
        "message_type": "request",
        "read_address": "10",
        "write_address": "20",
        "read_quantity": "2",
        "write_quantity": "3",
        "data_address": "",
        "data_qty": "",
    }
    addr, qty = app_instance.format_table_fields(val)
    assert "Чт:" in addr and "Зп:" in addr
    assert "Чт:" in qty and "Зп:" in qty
    # invalid numbers cause fallback
    val["read_address"] = "bad"
    addr2, qty2 = app_instance.format_table_fields(val)
    assert "bad" in addr2
    # other function codes
    val2 = {"function": 1, "message_type": "request", "data_address": "5", "data_qty": 10}
    addr3, qty3 = app_instance.format_table_fields(val2)
    assert addr3.startswith("0x") and qty3 == "10"
    # blank address returns empty string
    val3 = {"function": 1, "message_type": "request", "data_address": "", "data_qty": ""}
    addr4, qty4 = app_instance.format_table_fields(val3)
    assert addr4 == "" and qty4 == ""

    # format_data_field exception cases
    o = app_instance.format_data_field({"function_name":"exception","exception_code":5})
    assert "0x05" in o
    o2 = app_instance.format_data_field({"function_name":"exception","exception_code":"X"})
    assert "X" in o2
    o_none = app_instance.format_data_field({"function_name":"exception","exception_code":None})
    assert "неизвестный" in o_none
    o3 = app_instance.format_data_field({"function_name":"not","data":[1,2]})
    assert "0x0001" in o3


def test_add_parsed_data_duplicate(app_instance):
    frame = {"slave_id":1,"function":1,"data_qty":1,"data_address":1,"message_type":"req","exception_code":None,
             "timestamp":"t","function_name":"fn","byte_cnt":"","data":[]}
    app_instance.add_parsed_data(frame)
    app_instance.add_parsed_data(frame)
    key = (1,1,1,1,"req",None)
    assert app_instance.data_dict[key]["occurrences"] == 2


def test_clear_and_stop_start_buttons(app_instance, monkeypatch):
    # test clear
    app_instance.data_dict["x"] = 1
    app_instance.log_window.append("log")
    app_instance.last_master = "foo"
    app_instance.last_ok_color = "red"
    app_instance.clear_sniffer_view()
    assert app_instance.table.rowCount() == 0
    assert app_instance.data_dict == {}
    assert app_instance.log_window.toPlainText() == ""
    assert app_instance.last_master is None
    assert app_instance.last_ok_color == "blue"
    # test stop_sniffer
    dummy = MagicMock()
    app_instance.sniffer_thread = dummy
    app_instance.start_btn.setEnabled(False)
    app_instance.stop_btn.setEnabled(True)
    app_instance.stop_sniffer()
    assert app_instance.start_btn.isEnabled()
    assert not app_instance.stop_btn.isEnabled()
    assert "Сниффер остановлен" in app_instance.log_window.toPlainText()


def test_start_sniffer_creates_thread(monkeypatch, app_instance):
    # patch normalize and SnifferWorker
    monkeypatch.setattr("modbus_sniffer.gui.normalize_sniffer_config", lambda **kw: {**kw, 'timeout': 1.0})
    class DummyThread:
        def __init__(self, **kw):
            self.kw = kw
            self.log_signal = MagicMock()
            self.parsed_data_signal = MagicMock()
            self.finished = MagicMock()
        def start(self):
            self.started = True
        def stop(self):
            pass
    monkeypatch.setattr("modbus_sniffer.gui.SnifferWorker", DummyThread)
    app_instance.port_input.addItem("COM1")
    app_instance.baudrate_input.setCurrentText("9600")
    app_instance.parity_input.setCurrentText("even")
    app_instance.timeout_input.setText("100")
    app_instance.start_sniffer()
    assert isinstance(app_instance.sniffer_thread, DummyThread)
    assert not app_instance.start_btn.isEnabled()
    assert app_instance.stop_btn.isEnabled()
    # настройки заблокированы на время работы сниффера
    assert not app_instance.port_settings_grup.isEnabled()
    app_instance.stop_sniffer()
    assert app_instance.port_settings_grup.isEnabled()
    assert app_instance.start_btn.isEnabled()


def test_auto_resize_and_delegate():
    table = AutoResizeTable()
    table.resize_columns()
    delegate = AdvancedAlignDelegate()
    delegate.set_column_alignment(0, Qt.AlignmentFlag.AlignLeft)
    # we can't easily create a real index, but we can at least call initStyleOption without error
    from PyQt6.QtWidgets import QStyleOptionViewItem
    from PyQt6.QtCore import QModelIndex
    option = QStyleOptionViewItem()
    index = QModelIndex()
    delegate.initStyleOption(option, index)

