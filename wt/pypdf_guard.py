"""Import pypdf in a container whose system `cryptography` wheel is broken.

Why: pypdf's crypt-provider module tries `cryptography` first and catches ImportError; on the
remote lane's container the wheel is present but its Rust bindings cannot find `_cffi_backend`,
and the failure surfaces as a pyo3 PanicException (a BaseException, not an ImportError). Every
`import pypdf` then dies before the first check, in the render QA, in every test that reads a PDF
through it, and in the CLI canary that spawns its own interpreter. This guard catches that one case, clears
the half-imported modules, masks `cryptography` and imports again; pypdf falls through to its
pycryptodome or pure-Python provider, which is all an unencrypted render needs.

An ImportError (pypdf absent) is re-raised untouched. Any other failure whose traceback does not
run through `cryptography` is re-raised untouched. Pure aside from `sys.modules`.
"""
import sys
import traceback

MASKED = False


def _through_cryptography(exc):
    return any("cryptography" in (fr.filename or "") for fr in traceback.extract_tb(exc.__traceback__))


def import_pypdf():
    """The `pypdf` module, imported with `cryptography` masked when its import panics."""
    global MASKED
    try:
        import pypdf
        return pypdf
    except ImportError:
        raise
    except BaseException as exc:       # pyo3's PanicException derives from BaseException
        if not _through_cryptography(exc):
            raise
    for name in [k for k in sys.modules
                 if k == "pypdf" or k.startswith("pypdf.") or k == "cryptography" or k.startswith("cryptography.")]:
        del sys.modules[name]
    sys.modules["cryptography"] = None
    MASKED = True
    import pypdf
    return pypdf
