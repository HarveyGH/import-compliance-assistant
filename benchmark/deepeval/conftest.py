# Lets pytest import eval_checks/build_cases from this folder wherever it is run from.
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
