"""GitHub 软件管家 —— 程序入口。

用法：python main.py   （Windows 下也可直接双击 run.bat 或打包好的 exe）
"""
from __future__ import annotations

import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def _enable_dpi_awareness() -> None:
    """声明 DPI 感知，避免 Windows 把窗口整体位图拉伸导致字体发虚。

    必须在创建 Tk 窗口之前调用；失败时静默跳过（老系统没有 shcore）。
    """
    try:
        import ctypes

        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)  # 系统级 DPI 感知
        except (AttributeError, OSError):
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:  # noqa: BLE001
        pass


def main() -> int:
    try:
        _enable_dpi_awareness()
        from ghupdater.ui.app import App
        app = App()
        app.mainloop()
        return 0
    except Exception:  # noqa: BLE001
        log = Path(__file__).resolve().parent / "startup-error.log"
        try:
            log.write_text(traceback.format_exc(), encoding="utf-8")
        except OSError:
            pass
        try:
            import tkinter.messagebox as mb
            mb.showerror("启动失败", f"程序启动出错，详情见：\n{log}\n\n{traceback.format_exc()[-800:]}")
        except Exception:
            print(traceback.format_exc())
        return 1


if __name__ == "__main__":
    raise SystemExit(main())