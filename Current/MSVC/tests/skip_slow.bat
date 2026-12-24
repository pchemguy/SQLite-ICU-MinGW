@echo off


pytest --ignore=test_vec1_slow.py --ignore=test_plain_slow.py %*
