import unittest

import model_levels


def setUpModule() -> None:
    unittest.addModuleCleanup(setattr, model_levels, "is_proven", model_levels.is_proven)
    model_levels.is_proven = lambda model: True
