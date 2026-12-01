"""Authentication screen (LOGIN / REGISTER) for Connect Four Online."""

from __future__ import annotations

from typing import Any, Callable

import customtkinter as ctk

from protocol_const import (
    CMD_LOGIN,
    CMD_REGISTER,
    DEFAULT_ELO,
    DEFAULT_HOST,
    DEFAULT_PORT,
    format_error_message,
    validate_auth_input,
)


class AuthFrame(ctk.CTkFrame):
    """Login and registration view with client-side validation and server config."""

    MODE_LOGIN = "Đăng nhập"
    MODE_REGISTER = "Đăng ký"
    SHOW_SERVER_FIELDS = False

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        app: Any,
        on_login_success: Callable[[str, int, str, int], None],
        *,
        show_server_fields: bool | None = None,
    ) -> None:
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.on_login_success = on_login_success
        self._busy = False
        self._mode = self.MODE_LOGIN
        self._show_server_fields = (
            self.SHOW_SERVER_FIELDS if show_server_fields is None else bool(show_server_fields)
        )
        self.host_entry: ctk.CTkEntry | None = None
        self.port_entry: ctk.CTkEntry | None = None

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self._card = ctk.CTkFrame(self, width=440, corner_radius=14)
        self._card.grid(row=0, column=0, padx=24, pady=24)
        self._card.grid_columnconfigure(0, weight=1)
        self._card.grid_columnconfigure(1, weight=1)

        self._build_ui()

    def _build_ui(self) -> None:
        title = ctk.CTkLabel(
            self._card,
            text="Connect Four Online",
            font=ctk.CTkFont(size=24, weight="bold"),
        )
        title.grid(row=0, column=0, columnspan=2, padx=28, pady=(24, 18))

        if self._show_server_fields:
            # Server host & port
            host_label = ctk.CTkLabel(self._card, text="Máy chủ (Host)", anchor="w")
            host_label.grid(row=2, column=0, padx=(28, 8), pady=(0, 4), sticky="ew")
            port_label = ctk.CTkLabel(self._card, text="Cổng (Port)", anchor="w")
            port_label.grid(row=2, column=1, padx=(8, 28), pady=(0, 4), sticky="ew")

            self.host_entry = ctk.CTkEntry(self._card, placeholder_text=DEFAULT_HOST)
            self.host_entry.insert(0, DEFAULT_HOST)
            self.host_entry.grid(row=3, column=0, padx=(28, 8), pady=(0, 14), sticky="ew")

            self.port_entry = ctk.CTkEntry(self._card, placeholder_text=str(DEFAULT_PORT), width=110)
            self.port_entry.insert(0, str(DEFAULT_PORT))
            self.port_entry.grid(row=3, column=1, padx=(8, 28), pady=(0, 14), sticky="ew")

        # Mode switch
        self.mode_switch = ctk.CTkSegmentedButton(
            self._card,
            values=[self.MODE_LOGIN, self.MODE_REGISTER],
            command=self._on_mode_change,
        )
        self.mode_switch.set(self.MODE_LOGIN)
        self.mode_switch.grid(row=4, column=0, columnspan=2, padx=28, pady=(0, 16), sticky="ew")

        # Username
        user_label = ctk.CTkLabel(self._card, text="Tên đăng nhập", anchor="w")
        user_label.grid(row=5, column=0, columnspan=2, padx=28, pady=(0, 4), sticky="ew")
        self.user_entry = ctk.CTkEntry(
            self._card,
            placeholder_text="3–16 ký tự (chữ không dấu, số, _)",
            width=360,
        )
        self.user_entry.grid(row=6, column=0, columnspan=2, padx=28, pady=(0, 12), sticky="ew")
        self.user_entry.bind("<Return>", lambda _e: self._submit())

        # Password
        pass_label = ctk.CTkLabel(self._card, text="Mật khẩu", anchor="w")
        pass_label.grid(row=7, column=0, columnspan=2, padx=28, pady=(0, 4), sticky="ew")
        self.pass_entry = ctk.CTkEntry(
            self._card,
            placeholder_text="6–32 ký tự, không khoảng trắng",
            show="*",
            width=360,
        )
        self.pass_entry.grid(row=8, column=0, columnspan=2, padx=28, pady=(0, 8), sticky="ew")
        self.pass_entry.bind("<Return>", lambda _e: self._submit())

        # Confirm password (visible in REGISTER mode)
        self.confirm_label = ctk.CTkLabel(self._card, text="Xác nhận mật khẩu", anchor="w")
        self.confirm_entry = ctk.CTkEntry(
            self._card,
            placeholder_text="Nhập lại mật khẩu",
            show="*",
            width=360,
        )
        self.confirm_entry.bind("<Return>", lambda _e: self._submit())

        # Show password toggle
        self.show_pass_var = ctk.BooleanVar(value=False)
        self.show_pass_cb = ctk.CTkCheckBox(
            self._card,
            text="Hiển thị mật khẩu",
            variable=self.show_pass_var,
            command=self._toggle_password_visibility,
            font=ctk.CTkFont(size=12),
        )
        self.show_pass_cb.grid(row=11, column=0, columnspan=2, padx=28, pady=(4, 10), sticky="w")

        # Inline status / error message
        self.status_label = ctk.CTkLabel(
            self._card,
            text="",
            wraplength=360,
            justify="left",
            font=ctk.CTkFont(size=12),
            text_color="#F87171",
        )
        self.status_label.grid(row=12, column=0, columnspan=2, padx=28, pady=(0, 10), sticky="ew")

        # Submit button
        self.submit_btn = ctk.CTkButton(
            self._card,
            text=self.MODE_LOGIN,
            height=40,
            font=ctk.CTkFont(size=14, weight="bold"),
            command=self._submit,
        )
        self.submit_btn.grid(row=13, column=0, columnspan=2, padx=28, pady=(0, 24), sticky="ew")

    def _toggle_password_visibility(self) -> None:
        mask = "" if self.show_pass_var.get() else "*"
        self.pass_entry.configure(show=mask)
        self.confirm_entry.configure(show=mask)

    def _on_mode_change(self, selected: str) -> None:
        self._mode = selected
        self.submit_btn.configure(text=selected)
        self._set_status("", is_error=False)
        if selected == self.MODE_REGISTER:
            self.confirm_label.grid(row=9, column=0, columnspan=2, padx=28, pady=(4, 4), sticky="ew")
            self.confirm_entry.grid(row=10, column=0, columnspan=2, padx=28, pady=(0, 8), sticky="ew")
        else:
            self.confirm_label.grid_forget()
            self.confirm_entry.grid_forget()

    def _set_status(self, message: str, *, is_error: bool = True, is_success: bool = False) -> None:
        if is_success:
            color = "#34D399"
        elif is_error:
            color = "#F87171"
        else:
            color = "#93C5FD"
        self.status_label.configure(text=message, text_color=color)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        state = "disabled" if busy else "normal"
        widgets: list[Any] = [
            self.mode_switch,
            self.user_entry,
            self.pass_entry,
            self.confirm_entry,
            self.show_pass_cb,
            self.submit_btn,
        ]
        if self.host_entry is not None:
            widgets.append(self.host_entry)
        if self.port_entry is not None:
            widgets.append(self.port_entry)
        for widget in widgets:
            widget.configure(state=state)

    def _parse_server_address(self) -> tuple[str, int] | None:
        if not self._show_server_fields:
            return DEFAULT_HOST, DEFAULT_PORT
        assert self.host_entry is not None and self.port_entry is not None
        host = self.host_entry.get().strip()
        port_raw = self.port_entry.get().strip()
        if not host:
            self._set_status("Vui lòng nhập địa chỉ máy chủ (Host).", is_error=True)
            return None
        try:
            port = int(port_raw)
        except ValueError:
            self._set_status("Cổng (Port) phải là số nguyên từ 1 đến 65535.", is_error=True)
            return None
        if not (1 <= port <= 65535):
            self._set_status("Cổng (Port) phải nằm trong khoảng 1–65535.", is_error=True)
            return None
        return host, port

    def _submit(self) -> None:
        if self._busy:
            return

        address = self._parse_server_address()
        if address is None:
            return
        host, port = address

        username = self.user_entry.get().strip()
        password = self.pass_entry.get()
        is_register = self._mode == self.MODE_REGISTER

        validation_err = validate_auth_input(username, password, is_register=is_register)
        if validation_err is not None:
            self._set_status(validation_err, is_error=True)
            return

        if is_register and password != self.confirm_entry.get():
            self._set_status("Mật khẩu xác nhận không khớp.", is_error=True)
            return

        self._set_busy(True)
        self._set_status("Đang kết nối tới máy chủ...", is_error=False)

        def on_connected() -> None:
            if not self.winfo_exists():
                return
            cmd = CMD_REGISTER if is_register else CMD_LOGIN
            self._set_status(
                "Đang gửi yêu cầu đăng ký..." if is_register else "Đang đăng nhập...",
                is_error=False,
            )
            try:
                self.app.client.send_command(
                    cmd,
                    {"user": username, "pass": password},
                    on_ok=lambda msg: self._on_auth_ok(
                        msg, is_register=is_register, username=username, host=host, port=port
                    ),
                    on_err=self._on_auth_err,
                )
            except (ConnectionError, ValueError) as exc:
                self._set_busy(False)
                self._set_status(f"Không thể gửi yêu cầu: {exc}", is_error=True)

        def on_connect_fail(err_text: str) -> None:
            if not self.winfo_exists():
                return
            self._set_busy(False)
            self._set_status(err_text, is_error=True)

        self.app.ensure_connected(host, port, on_ready=on_connected, on_fail=on_connect_fail)

    def _on_auth_ok(
        self,
        msg: dict[str, Any],
        *,
        is_register: bool,
        username: str,
        host: str,
        port: int,
    ) -> None:
        self._set_busy(False)
        if is_register:
            self.mode_switch.set(self.MODE_LOGIN)
            self._on_mode_change(self.MODE_LOGIN)
            self.user_entry.delete(0, "end")
            self.user_entry.insert(0, username)
            self.pass_entry.delete(0, "end")
            self.confirm_entry.delete(0, "end")
            self._set_status("Đăng ký thành công! Vui lòng đăng nhập.", is_error=False, is_success=True)
            self.pass_entry.focus_set()
            return

        elo = int(msg.get("elo", DEFAULT_ELO))
        self._set_status("", is_error=False)
        self.on_login_success(username, elo, host, port)

    def _on_auth_err(self, msg: dict[str, Any]) -> None:
        self._set_busy(False)
        code = msg.get("code")
        reason = msg.get("reason")
        self._set_status(format_error_message(code, reason), is_error=True)

    def reset_state(self, message: str | None = None, *, is_error: bool = False) -> None:
        """Restore form controls when returning from logout or disconnect."""
        self._set_busy(False)
        self.pass_entry.delete(0, "end")
        self.confirm_entry.delete(0, "end")
        if message:
            self._set_status(message, is_error=is_error, is_success=not is_error)
        else:
            self._set_status("", is_error=False)
