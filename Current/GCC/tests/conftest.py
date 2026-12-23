from pathlib import Path

import pytest


def pytest_addoption(parser, pluginmanager):
    """Keep strict configuration usable with or without pytest-asyncio."""
    if not any(pluginmanager.hasplugin(name) for name in ("asyncio", "pytest_asyncio.plugin")):
        parser.addini("asyncio_default_fixture_loop_scope", "Loop scope for async fixtures.")
    parser.addoption("--build-root", type=Path, help="Dedicated output root reused by the native build tests.")
    parser.addoption(
        "--check-deployment", action="store_true",
        help="Repeat ldd and the shared client probe without LD_LIBRARY_PATH. "
             "All runtime dependencies must be available without the override.",
    )


@pytest.fixture(scope="session")
def build_root(pytestconfig, tmp_path_factory):
    requested = pytestconfig.getoption("--build-root")
    return requested.resolve() if requested else tmp_path_factory.mktemp("gcc-build")
