"""Check the launch path separately from executable identity and release hashes."""
from pathlib import Path


def check_launch(exe, *, packaged):
    exe = Path(exe)
    if packaged or exe.name.lower() != "qwenlocalchat.winui.exe":
        return
    required = ("Microsoft.WindowsAppRuntime.dll", "Microsoft.UI.Xaml.dll",
                "resources.pri", "App.xbf", "MainPage.xbf", "Assets/AppIconMark.png",
                "Assets/AppIcon.ico", "Assets/LocalAiSignature.png")
    missing = [key for key in required if not (exe.parent / key).is_file()
               or not (exe.parent / key).stat().st_size]
    if missing:
        raise RuntimeError("Use the self-contained release or the registered package probe. "
                           "Missing runtime or resources: " + ", ".join(missing))
    # The unpackaged build loads the copied index. A rebuild can change the XAML
    # connection IDs without updating that copy, even if all the files exist.
    generated = exe.with_suffix(".pri")
    if generated.is_file() and (exe.parent / "resources.pri").read_bytes() != generated.read_bytes():
        raise RuntimeError(f"resources.pri differs from {generated.name}. "
                           "Refresh PRI and XBF files together from the same build before launching.")
