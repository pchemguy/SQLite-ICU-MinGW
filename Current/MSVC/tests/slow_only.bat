@echo off


set "SQLITE_TEST_PLAIN_BUILD=1"
pytest test_vec1_slow.py test_plain_slow.py %*
