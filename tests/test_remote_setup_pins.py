"""setup_env.sh installs a manifest when its pins do not hold, not only
when a package fails to import.

The cloud image ships pandas 3.0.5 and numpy 2.5.3. requirements-test.txt pins 2.3.3 and 2.2.6, and
an import test (`python3 -c "import pytest, pandas, numpy, requests"`) passes on the image's own
copies, so it cannot tell whether the pins are installed. tools/remote_setup/pins.py reads the exact pins and compares them with the installed
versions. These tests hold its parsing and its verdicts with a fake version lookup, and hold
setup_env.sh to asking it for both manifests. Synthetic manifests only."""
import importlib.metadata
import importlib.util
import io
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SETUP = ROOT / "tools" / "remote_setup" / "setup_env.sh"


def _pins():
    spec = importlib.util.spec_from_file_location("pins", ROOT / "tools" / "remote_setup" / "pins.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _lookup(installed):
    def version_of(name):
        if name not in installed:
            raise importlib.metadata.PackageNotFoundError(name)
        return installed[name]
    return version_of


MANIFEST = """# a comment line
pytest==9.9.1
pandas==2.3.3   # the WHY sits here in the real file
numpy == 2.2.6
requests[socks]==2.34.2

-r other.txt
colorama==0.4.6; sys_platform == "win32"
urllib3>=2
"""


def test_only_exact_pins_are_read_and_markers_options_and_ranges_are_left_to_pip():
    assert _pins().pins(MANIFEST) == [("pytest", "9.9.1"), ("pandas", "2.3.3"),
                                      ("numpy", "2.2.6"), ("requests", "2.34.2")]


def test_the_cloud_image_case_is_reported_as_drift():
    pm = _pins()
    pinned = pm.pins(MANIFEST)
    image = _lookup({"pytest": "9.9.1", "pandas": "3.0.5", "numpy": "2.5.3", "requests": "2.34.2"})
    assert pm.drift(pinned, image) == ["pandas 3.0.5 installed, pinned 2.3.3",
                                       "numpy 2.5.3 installed, pinned 2.2.6"]


def test_a_missing_package_is_drift_and_matching_pins_are_not():
    pm = _pins()
    pinned = pm.pins(MANIFEST)
    assert pm.drift(pinned, _lookup({"pytest": "9.9.1", "numpy": "2.2.6", "requests": "2.34.2"})) == [
        "pandas not installed, pinned 2.3.3"]
    held = _lookup({"pytest": "9.9.1", "pandas": "2.3.3", "numpy": "2.2.6", "requests": "2.34.2"})
    assert pm.drift(pinned, held) == []


def test_a_local_label_satisfies_a_pin_without_one_as_pips_double_equals_does():
    pm = _pins()
    assert pm.drift([("torch", "2.1.0")], _lookup({"torch": "2.1.0+cpu"})) == []
    assert pm.drift([("torch", "2.1.0+cpu")], _lookup({"torch": "2.1.0"})) == [
        "torch 2.1.0 installed, pinned 2.1.0+cpu"]


def test_the_cli_exits_0_when_pins_hold_1_on_drift_and_2_on_an_unreadable_manifest(tmp_path):
    pm = _pins()
    path = tmp_path / "requirements-test.txt"
    path.write_text("pandas==2.3.3\n", encoding="utf-8")
    out = io.StringIO()
    assert pm.main([str(path)], version_of=_lookup({"pandas": "2.3.3"}), out=out) == 0
    assert out.getvalue() == ""
    out = io.StringIO()
    assert pm.main([str(path)], version_of=_lookup({"pandas": "3.0.5"}), out=out) == 1
    assert out.getvalue() == "remote_setup: pandas 3.0.5 installed, pinned 2.3.3 (requirements-test.txt)\n"
    assert pm.main([str(tmp_path / "absent.txt")], out=io.StringIO()) == 2


def test_setup_env_asks_pins_for_both_manifests_and_no_longer_trusts_an_import():
    text = SETUP.read_text(encoding="utf-8")
    assert 'python3 "$PINS" "$MANIFEST"' in text
    assert 'python3 "$PINS" "$RENDER"' in text
    assert "import pytest, pandas, numpy, requests" not in text
    assert "import reportlab, pypdf, pymupdf" not in text
