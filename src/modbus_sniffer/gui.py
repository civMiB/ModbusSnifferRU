from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QComboBox,
    QCheckBox,
    QRadioButton,
    QButtonGroup,
    QGroupBox,
    QPushButton,
    QTextEdit,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QStyledItemDelegate,
    QHeaderView,
)
from PyQt6.QtGui import QFontMetrics
from PyQt6.QtSerialPort import QSerialPortInfo
import sys
import platform
from modbus_sniffer.serial_snooper import SerialSnooper
from modbus_sniffer.sniffer_utils import normalize_sniffer_config
from modbus_sniffer.main_logger import configure_logging


class AutoResizeTable(QTableWidget):
    def __init__(self):
        super().__init__()
        self.setup_table()

    def setup_table(self):
        self.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )
        self.verticalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )

        # Resize the column after addind data to table
        self.model().dataChanged.connect(self.resize_columns)

    def resize_columns(self):
        self.resizeColumnsToContents()
        self.resizeRowsToContents()


class AdvancedAlignDelegate(QStyledItemDelegate):
    def __init__(self):
        super().__init__()
        self.column_alignments = {}

    def set_column_alignment(
        self, col, horizontal, vertical=Qt.AlignmentFlag.AlignVCenter
    ):
        self.column_alignments[col] = (horizontal, vertical)

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)

        if index.column() in self.column_alignments:
            h_align, v_align = self.column_alignments[index.column()]
            option.displayAlignment = h_align | v_align


class SnifferWorker(QThread):
    log_signal = pyqtSignal(str)
    parsed_data_signal = pyqtSignal(dict)

    def __init__(
        self,
        port,
        baudrate,
        parity,
        timeout,
        csv_log,
        raw_log,
        raw_only,
        daily_file,
        log_to_file,
    ):
        super().__init__()
        self.port = port
        self.baud = baudrate
        self.parity = parity
        self.timeout = timeout
        self.csv_log = csv_log
        self.raw_log = raw_log
        self.raw_only = raw_only
        self.daily_file = daily_file
        self.log_to_file = log_to_file
        self.running = True
        self.log = configure_logging(
            log_to_file=self.log_to_file,
            daily_file=daily_file,
            gui_callback=self.emit_log,
        )

    def emit_log(self, msg):
        self.log_signal.emit(msg)

    def handle_parsed_data(self, data):
        self.parsed_data_signal.emit(data)

    def _friendly_error(self, exc):
        """Человекочитаемое сообщение об ошибке запуска сниффера."""
        import serial
        if isinstance(exc, serial.SerialException):
            msg = str(exc)
            if "PermissionError" in msg or "Отказано в доступе" in msg:
                return f"Порт {self.port} занят другой программой."
            if "FileNotFoundError" in msg or "не существует" in msg:
                return f"Порт {self.port} не найден."
            return f"Не удалось открыть порт {self.port}: {msg}"
        return f"Ошибка сниффера: {exc}"

    def run(self):
        try:
            with SerialSnooper(
                main_logger=self.log,
                port=self.port,
                baud=self.baud,
                parity=self.parity,
                timeout=self.timeout,
                raw_log=self.raw_log,
                raw_only=self.raw_only,
                csv_log=self.csv_log,
                daily_file=self.daily_file,
                data_handler=self.handle_parsed_data,
            ) as sniffer:
                while self.running:
                    data = sniffer.read_raw()
                    sniffer.process_data(data)

        except Exception as e:
            self.log.error(self._friendly_error(e))

    def stop(self):
        self.running = False
        self.quit()
        self.wait()


class GUIApp(QWidget):
    @staticmethod
    def _centered_geometry(width, height):
        """Geometry tuple placing a width x height window at screen center."""
        screen = QApplication.primaryScreen()
        if screen is None:
            return 100, 100, width, height
        avail = screen.availableGeometry()
        x = avail.x() + max(0, (avail.width() - width) // 2)
        y = avail.y() + max(0, (avail.height() - height) // 2)
        return x, y, width, height

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Сниффер Modbus RTU")
        self.setGeometry(*self._centered_geometry(1400, 600))

        self.last_master = None
        self.last_ok_color = "blue"
        self.pending_master = None
        self.pending_color = None
        self.pending_post = []  # сырые кадры ответа, ждущие «Слейв →»

        self.pastel_green = "#22F583"
        self.pastel_blue = "#227EF5"
        self.request_color = "#222CF5"  # синий: запрос мастера
        self.response_color = "#03B039"  # зелёный: ответ слейва
        self.pastel_red = "#F51E00"
        self.pastel_orange = "#FFD3B6"

        self.layout = QVBoxLayout()
        self.top_layout = QHBoxLayout()

        # ---------- Grid layout for settings ----------
        # Grupa łącząca oba layouty
        self.port_settings_grup = QGroupBox("Настройки")

        # Główny layout pionowy wewnątrz grupy
        main_settings_layout = QVBoxLayout()

        # ------- settings_layout: ustawienia portu (poziomo) -------
        self.settings_layout = QHBoxLayout()
        self.settings_layout.setAlignment(Qt.AlignmentFlag.AlignLeft)

        self.port_label = QLabel("Порт:")
        self.port_input = QComboBox()
        self.port_input.setEditable(False)  # только выбор из списка
        self.port_input.setMinimumWidth(150)

        # def refresh_serial_ports():
        #     self.port_input.clear()
        #     available_ports = QSerialPortInfo.availablePorts()
        #     for port in available_ports:
        #         self.port_input.addItem(port.systemLocation())

        def refresh_serial_ports():
            self.port_input.clear()
            available_ports = QSerialPortInfo.availablePorts()
            if not available_ports:
                # прочерк: виден, но выбрать его нельзя
                self.port_input.addItem("-")
                item = self.port_input.model().item(0)
                item.setEnabled(False)
                return
            for port in available_ports:
                system_location = port.systemLocation()
                if platform.system() == "Windows" and system_location.startswith(
                    "\\\\.\\"
                ):
                    clean_name = system_location.replace("\\\\.\\", "")
                else:
                    clean_name = system_location
                self.port_input.addItem(clean_name)

        self.port_input.showPopup = lambda orig=self.port_input.showPopup: (
            refresh_serial_ports(),
            orig(),
        )[1]

        # значение по умолчанию: первый обнаруженный порт
        refresh_serial_ports()
        if self.port_input.count() > 0:
            self.port_input.setCurrentIndex(0)

        self.settings_layout.addWidget(
            self.port_label, alignment=Qt.AlignmentFlag.AlignRight
        )
        self.settings_layout.addWidget(
            self.port_input, alignment=Qt.AlignmentFlag.AlignLeft
        )

        self.baudrate_label = QLabel("Скорость:")
        self.baudrate_input = QComboBox()
        self.baudrate_input.addItems(["9600", "19200", "38400", "57600", "115200", "230400", "460800", "921600"])
        self.settings_layout.addWidget(
            self.baudrate_label, alignment=Qt.AlignmentFlag.AlignRight
        )
        self.settings_layout.addWidget(
            self.baudrate_input, alignment=Qt.AlignmentFlag.AlignLeft
        )

        self.parity_label = QLabel("Чётность:")
        self.parity_input = QComboBox()
        self.parity_input.addItems(["none", "even", "odd"])
        # шире на 30% относительно естественной ширины
        self.parity_input.setMinimumWidth(
            int(self.parity_input.sizeHint().width() * 1.3)
        )
        self.settings_layout.addWidget(
            self.parity_label, alignment=Qt.AlignmentFlag.AlignRight
        )
        self.settings_layout.addWidget(
            self.parity_input, alignment=Qt.AlignmentFlag.AlignLeft
        )

        # ------- timeout_layout --------------------------------------
        self.timeout_layout = QHBoxLayout()
        self.timeout_layout.setAlignment(Qt.AlignmentFlag.AlignLeft)

        self.timeout_label = QLabel("Таймаут порта:")
        self.timeout_input = QLineEdit("100")
        self.timeout_unit_label = QLabel("ms")
        self.timeout_input.setMaxLength(5)
        self.timeout_input.setAlignment(Qt.AlignmentFlag.AlignRight)

        self.timeout_layout.addWidget(
            self.timeout_label, alignment=Qt.AlignmentFlag.AlignLeft
        )
        self.timeout_layout.addWidget(
            self.timeout_input, alignment=Qt.AlignmentFlag.AlignLeft
        )
        self.timeout_layout.addWidget(
            self.timeout_unit_label, alignment=Qt.AlignmentFlag.AlignLeft
        )

        # ------- строка 1: режим вывода (три положения) ---------------
        self.mode_layout = QHBoxLayout()
        self.mode_layout.setAlignment(Qt.AlignmentFlag.AlignLeft)

        self.mode_decode = QRadioButton("Декодирование")
        self.mode_decode_raw = QRadioButton("Декодирование + сырые кадры")
        self.mode_raw_only = QRadioButton("Только сырые кадры")
        self.mode_group = QButtonGroup(self)
        self.mode_group.addButton(self.mode_decode)
        self.mode_group.addButton(self.mode_decode_raw)
        self.mode_group.addButton(self.mode_raw_only)
        self.mode_decode.setChecked(True)  # режим по умолчанию
        # CSV пишется только при декодировании — в сыром режиме чекбокс
        # недоступен и галочка снимается
        self.mode_group.buttonToggled.connect(
            lambda btn, checked: self._sync_csv_availability()
        )
        self.mode_layout.addWidget(
            self.mode_decode, alignment=Qt.AlignmentFlag.AlignLeft
        )
        self.mode_layout.addWidget(
            self.mode_decode_raw, alignment=Qt.AlignmentFlag.AlignLeft
        )
        self.mode_layout.addWidget(
            self.mode_raw_only, alignment=Qt.AlignmentFlag.AlignLeft
        )

        # ------- строка 2: чекбоксы ------------------------------------
        self.options_layout = QHBoxLayout()
        self.options_layout.setAlignment(Qt.AlignmentFlag.AlignLeft)

        self.log_to_file_checkbox = QCheckBox("Лог в файл")
        self.csv_checkbox = QCheckBox("Данные в CSV")
        self.daily_file_checkbox = QCheckBox("Суточная ротация")

        font_metrics = QFontMetrics(self.timeout_input.font())
        char_width = font_metrics.horizontalAdvance("0")
        self.timeout_input.setFixedWidth(char_width * 5 + 10)

        self.options_layout.addWidget(
            self.log_to_file_checkbox, alignment=Qt.AlignmentFlag.AlignLeft
        )
        self.options_layout.addWidget(
            self.csv_checkbox, alignment=Qt.AlignmentFlag.AlignLeft
        )
        self.options_layout.addWidget(
            self.daily_file_checkbox, alignment=Qt.AlignmentFlag.AlignLeft
        )

        # ------- Add all layouts to group -------
        main_settings_layout.addLayout(self.settings_layout)
        main_settings_layout.addLayout(self.timeout_layout)
        main_settings_layout.addLayout(self.mode_layout)
        main_settings_layout.addLayout(self.options_layout)
        self.port_settings_grup.setLayout(main_settings_layout)

        # Dodaj grupę do głównego layoutu aplikacji
        self.layout.addWidget(self.port_settings_grup)

        # ---------- Start/Stop Buttons ----------
        self.button_layout = QHBoxLayout()
        self.start_btn = QPushButton("Старт")
        self.stop_btn = QPushButton("Стоп")
        self.clear_btn = QPushButton("Очистить")
        self.stop_btn.setEnabled(False)
        self.button_layout.addWidget(self.start_btn)
        self.button_layout.addWidget(self.stop_btn)
        self.button_layout.addWidget(self.clear_btn)
        self.layout.addLayout(self.button_layout)

        # ---------- Tabs ----------
        self.tabs = QTabWidget()
        self.tab1 = QWidget()
        self.tab2 = QWidget()

        self.tabs.addTab(self.tab1, "Лог")
        self.tabs.addTab(self.tab2, "Разобранные данные")

        # Tab 1
        self.log_window = QTextEdit()
        self.log_window.setReadOnly(True)
        self.tab1_layout = QVBoxLayout()
        self.tab1_layout.addWidget(self.log_window)
        self.tab1.setLayout(self.tab1_layout)

        # Tab 2
        self.table = QTableWidget()
        self.table.setColumnCount(10)
        self.table.setHorizontalHeaderLabels(
            [
                "Время",
                "Функция",
                "Название функции",
                "Тип",
                "ID устройства",
                "Адрес",
                "Кол-во",
                "Байт",
                "Данные",
                "Повторы",
            ]
        )

        delegate = AdvancedAlignDelegate()
        delegate.set_column_alignment(0, Qt.AlignmentFlag.AlignLeft)
        delegate.set_column_alignment(2, Qt.AlignmentFlag.AlignLeft)
        delegate.set_column_alignment(3, Qt.AlignmentFlag.AlignLeft)
        delegate.set_column_alignment(8, Qt.AlignmentFlag.AlignLeft)
        delegate.set_column_alignment(
            1, Qt.AlignmentFlag.AlignHCenter, Qt.AlignmentFlag.AlignVCenter
        )
        delegate.set_column_alignment(
            4, Qt.AlignmentFlag.AlignHCenter, Qt.AlignmentFlag.AlignVCenter
        )
        delegate.set_column_alignment(
            5, Qt.AlignmentFlag.AlignHCenter, Qt.AlignmentFlag.AlignVCenter
        )
        delegate.set_column_alignment(
            6, Qt.AlignmentFlag.AlignHCenter, Qt.AlignmentFlag.AlignVCenter
        )
        delegate.set_column_alignment(
            7, Qt.AlignmentFlag.AlignHCenter, Qt.AlignmentFlag.AlignVCenter
        )
        delegate.set_column_alignment(
            9, Qt.AlignmentFlag.AlignHCenter, Qt.AlignmentFlag.AlignVCenter
        )
        self.table.setItemDelegate(delegate)

        header = self.table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignCenter)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(9, QHeaderView.ResizeMode.ResizeToContents)
        self.table.resizeColumnsToContents()

        self.tab2_layout = QVBoxLayout()
        self.tab2_layout.addWidget(self.table)
        self.tab2.setLayout(self.tab2_layout)

        self.layout.addWidget(self.tabs)
        self.setLayout(self.layout)

        self.sniffer_thread = None
        self.data_dict = {}

        # Events
        self.start_btn.clicked.connect(self.start_sniffer)
        self.stop_btn.clicked.connect(self.stop_sniffer)
        self.clear_btn.clicked.connect(self.clear_sniffer_view)

    def start_sniffer(self):
        port = self.port_input.currentText()
        if not port or port == "-":
            self.log_window.append(
                f"<b><span style='color:{self.pastel_red}'>"
                f"[ОШИБКА] COM-порты не обнаружены. "
                f"Подключите USB-RS485 адаптер и повторите.</span></b>"
            )
            return
        baudrate = int(self.baudrate_input.currentText())
        parity_str = self.parity_input.currentText()
        timeout_input = self.timeout_input.text()
        timeout_input = None if timeout_input == "" else timeout_input
        log_to_file = self.log_to_file_checkbox.isChecked()
        mode = self.mode_group.checkedButton()
        raw = mode is self.mode_decode_raw          # декодирование + сырые кадры
        raw_only = mode is self.mode_raw_only        # только сырые данные
        daily_file = self.daily_file_checkbox.isChecked()
        csv = self.csv_checkbox.isChecked()

        config = normalize_sniffer_config(
            port=port,
            baudrate=baudrate,
            parity_str=parity_str,
            timeout_input=timeout_input,
            log_to_file=log_to_file,
            raw=raw,
            raw_only=raw_only,
            daily_file=daily_file,
            csv=csv,
            GUI=True,
        )

        self._append_separator()
        self.log_window.append(
            f"<span style='color:black'>[ИНФО] Запуск сниффера: "
            f"{config['port']}, {config['baudrate']}, чётность {parity_str}, таймаут {config['timeout']}</span>"
        )
        self._append_separator()

        self.sniffer_thread = SnifferWorker(**config)
        self.sniffer_thread.log_signal.connect(self.update_log_window)
        self.sniffer_thread.parsed_data_signal.connect(self.update_parsed_data)
        # по завершении потока (в т.ч. при сбое) разблокировать настройки
        self.sniffer_thread.finished.connect(self._on_sniffer_finished)
        self.sniffer_thread.start()

        # настройки фиксируются на время работы сниффера
        self.port_settings_grup.setEnabled(False)
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)

    def _on_sniffer_finished(self):
        """Поток сниффера завершён (Стоп или сбой) — настройки снова доступны."""
        self.port_settings_grup.setEnabled(True)
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)

    def stop_sniffer(self):
        if self.sniffer_thread:
            self.sniffer_thread.stop()
        self._flush_pending(unanswered=True)
        self._on_sniffer_finished()
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self._append_separator()
        self.log_window.append(
            "<span style='color:black'>[ИНФО] Сниффер остановлен.</span>"
        )
        self._append_separator()

    def clear_sniffer_view(self):
        print("cleared")
        self.table.setRowCount(0)
        self.data_dict.clear()

        self.log_window.clear()

        self.last_master = None
        self.last_ok_color = "blue"
        self.pending_master = None
        self.pending_color = None
        self.pending_post = []

    def _append_colored(self, text, color, extra=""):
        self.log_window.append(f"<span style='color:{color}'>{text}</span>{extra}")

    def _append_separator(self):
        self.log_window.append(
            "<span style='color:#B0B0B0'>" + "─" * 60 + "</span>"
        )

    def _sync_csv_availability(self):
        """CSV возможен только при декодировании; в сыром режиме — выключен и снят."""
        raw_only = self.mode_group.checkedButton() is self.mode_raw_only
        self.csv_checkbox.setEnabled(not raw_only)
        if raw_only:
            self.csv_checkbox.setChecked(False)

    def _raw_color(self, entry):
        if "(исключение)" in entry:
            return self.pastel_red
        if "(ответ)" in entry:
            return self.response_color
        if "(запрос)" in entry:
            return self.request_color
        # «Сырой кадр» без направления (raw-only) — той же синей гаммой
        return self.request_color

    def _flush_pending(self, unanswered):
        """Печать блока: запрос мастера [+ сырые кадры ответа]. Красный, если ответа нет."""
        if self.pending_master is None:
            return
        color = self.pastel_red if unanswered else self.pending_color
        self._append_colored(self.pending_master, color)
        for post in self.pending_post:
            self._append_colored(post, self._raw_color(post))
        self.last_master = "answered" if not unanswered else "no response"
        self.pending_master = None
        self.pending_color = None
        self.pending_post = []

    def update_log_window(self, log_entry):
        """
        Update logs in log view window with coloring.

        Fixed colors: master request = light blue, slave reply = blue,
        unanswered request = red. A master request is buffered until its
        fate is known (reply / next request / stop).
        """
        if "Мастер" in log_entry:
            # previous request left unanswered -> red
            self._flush_pending(unanswered=True)
            self.pending_color = self.request_color
            self.pending_master = log_entry
            self.last_master = "no response"
        elif "Слейв" in log_entry:
            self._flush_pending(unanswered=False)
            self._append_colored(log_entry, self.response_color)
        elif "Сырой кадр" in log_entry:
            if self.pending_master is not None:
                # сырой кадр ответа ждёт своего «Слейв →» — в блок к запросу
                self.pending_post.append(log_entry)
            else:
                self._append_colored(log_entry, self._raw_color(log_entry))
        else:
            # INFO/WARN and any other lines: flush pending as unanswered
            self._flush_pending(unanswered=True)
            if log_entry.startswith("[ОШИБКА]"):
                self.log_window.append(
                    f"<b><span style='color:{self.pastel_red}'>{log_entry}</span></b>"
                )
            else:
                # явный чёрный: не наследовать формат предыдущей HTML-вставки
                self._append_colored(log_entry, "black")

    def update_parsed_data(self, data):
        if isinstance(data, dict):
            self.add_parsed_data(data)
        elif isinstance(data, list):
            for frame in data:
                self.add_parsed_data(frame)
        else:
            self.log_window.append(
                f"[ПРЕДУПР.] Неожиданный тип данных: {type(data)} - {data}"
            )

    def format_table_fields(self, value):
        """
        Formats the address and quantity fields depending on function code and message type.
        Returns (formatted_address, formatted_quantity)
        """
        function = value.get("function")
        message_type = value.get("message_type")

        if function == 23 and message_type == "request":
            try:
                read_addr = int(value["read_address"])
                write_addr = int(value["write_address"])
                read_qty = int(value["read_quantity"])
                write_qty = int(value["write_quantity"])
                formatted_address = f"Чт: 0x{read_addr:04X} Зп: 0x{write_addr:04X}"
                formatted_quantity = f"Чт: {read_qty} Зп: {write_qty}"
            except (ValueError, TypeError):
                formatted_address = (
                    f"Чт: {value['read_address']} Зп: {value['write_address']}"
                )
                formatted_quantity = (
                    f"Чт: {value['read_quantity']} Зп: {value['write_quantity']}"
                )
        else:
            # Fallback for other function codes
            data_address = value.get("data_address")
            if data_address is not None and str(data_address).strip():
                try:
                    formatted_address = f"0x{int(data_address):04X}"
                except (ValueError, TypeError):
                    formatted_address = str(data_address)
            else:
                formatted_address = ""

            formatted_quantity = str(value.get("data_qty", ""))

        return formatted_address, formatted_quantity

    def format_data_field(self, value):
        """
        Formats data column (col 8). If 'exception', shows exception code.
        Otherwise formats as list of uint16_t words in hex (big-endian).
        """
        fn = str(value.get("function_name", "")).lower()
        if fn in ("exception", "исключение"):
            exception_code = value.get("exception_code")
            if exception_code is not None:
                try:
                    return f"Код исключения: 0x{int(exception_code):02X}"
                except (ValueError, TypeError):
                    return f"Код исключения: {exception_code}"
            else:
                return "Код исключения: неизвестный"
        else:
            return ", ".join(f"0x{byte:04X}" for byte in value["data"])

    def add_parsed_data(self, frame):
        key = (
            frame["slave_id"],
            frame["function"],
            frame["data_qty"],
            frame["data_address"],
            frame["message_type"],
            frame["exception_code"],
        )
        timestamp = frame.get("timestamp", "")
        message_type = frame.get("message_type", "")
        data = frame.get("data", [])

        if key in self.data_dict:
            self.data_dict[key]["occurrences"] += 1
            self.data_dict[key]["timestamp"] = timestamp
            self.data_dict[key]["data"] = data
        else:
            self.data_dict[key] = {
                "timestamp": timestamp,
                "message_type": message_type,
                "slave_id": frame["slave_id"],
                "function": frame["function"],
                "function_name": frame["function_name"],
                "data_address": frame["data_address"],
                "data_qty": frame["data_qty"],
                "byte_count": frame["byte_cnt"],
                "data": data,
                "occurrences": 1,
                "exception_code": frame["exception_code"],
                # FC 23 additional fields
                "read_address": frame.get("read_address", ""),
                "read_quantity": frame.get("read_quantity", ""),
                "write_address": frame.get("write_address", ""),
                "write_quantity": frame.get("write_quantity", ""),
            }

        self.update_parsed_data_table()

    def update_parsed_data_table(self):
        self.table.setRowCount(0)
        for key, value in self.data_dict.items():
            row_position = self.table.rowCount()
            self.table.insertRow(row_position)
            # Data adress field formating i case if emty str recived
            # data_address = value.get("data_address")
            # hex_address = ""
            # if data_address is not None and str(data_address).strip():
            #     try:
            #         hex_address = f"0x{int(data_address):04X}"
            #     except (ValueError, TypeError):
            #         hex_address = str(data_address)

            formatted_address, formatted_quantity = self.format_table_fields(value)
            formatted_data = self.format_data_field(value)

            # Adding data to table view
            self.table.setItem(
                row_position, 0, QTableWidgetItem(value["timestamp"].replace("T", " "))
            )
            self.table.setItem(row_position, 3, QTableWidgetItem(value["message_type"]))
            self.table.setItem(
                row_position, 4, QTableWidgetItem(str(value["slave_id"]))
            )
            self.table.setItem(
                row_position, 1, QTableWidgetItem(f"0x{value['function']:02X}")
            )
            self.table.setItem(
                row_position, 2, QTableWidgetItem(value["function_name"])
            )
            self.table.setItem(row_position, 5, QTableWidgetItem(formatted_address))
            self.table.setItem(row_position, 6, QTableWidgetItem(formatted_quantity))
            self.table.setItem(
                row_position, 7, QTableWidgetItem(str(value["byte_count"]))
            )
            self.table.setItem(row_position, 8, QTableWidgetItem(formatted_data))
            self.table.setItem(
                row_position, 9, QTableWidgetItem(str(value["occurrences"]))
            )

        self.table.resizeColumnsToContents()


def main():
    app = QApplication(sys.argv)
    window = GUIApp()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
