"""Keep the MSVC tests runnable with plain pytest."""


def pytest_addoption(parser, pluginmanager):
    # Recognize the setting in pytest.ini when pytest-asyncio is absent or disabled.
    if not any(pluginmanager.hasplugin(name) for name in ("asyncio", "pytest_asyncio.plugin")):
        parser.addini("asyncio_default_fixture_loop_scope", "Loop scope for async fixtures.")
