# SPDX-License-Identifier: BSD-2-Clause
"""Keep object inspection verdicts active under Python optimization."""
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('runtime_check', Path(__file__).with_name('check.py'))
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)

OBJECT = '''TEXT runtime.write1(SB)
MOVL 0x18(SP), DX
MOVQ 0x8(SP), DI
MOVQ 0x10(SP), SI
MOVL $0x21001, AX
INT $0x81
MOVL AX, 0x20(SP)
RET
TEXT runtime.exit(SB)
MOVL 0x8(SP), DI
MOVL $0x100e7, AX
INT $0x81
UD2
JMP 0x100
'''


class ObjectGuard(unittest.TestCase):
    def test_valid_instruction_shape(self):
        check.verify_disassembly(OBJECT)

    def test_wrong_operations(self):
        for operation in ('0x21001', '0x100e7'):
            with self.subTest(operation=operation), self.assertRaisesRegex(RuntimeError, 'operation mismatch'):
                check.verify_disassembly(OBJECT.replace(operation, '0x10001'))

    def test_traps_must_belong_to_each_function(self):
        wrong = OBJECT.replace('INT $0x81\n', '', 1).replace('UD2', 'INT $0x81\nUD2')
        with self.assertRaisesRegex(RuntimeError, 'one native interrupt'):
            check.verify_disassembly(wrong)

    def test_wrong_result_offset_and_returning_exit(self):
        for wrong in (OBJECT.replace('0x20(SP)', '0x18(SP)'), OBJECT.replace('UD2', 'RET')):
            with self.assertRaises(RuntimeError):
                check.verify_disassembly(wrong)


if __name__ == '__main__':
    unittest.main()
