import unittest

import leak_guard
import proven_model


def setUpModule():
    unittest.enterModuleContext(leak_guard.watching([]))


def set_up_with_a_proven_model():
    proven_model.setUpModule()
    setUpModule()
