"""A repeated matrix cannot hide absent cells behind aggregate counts."""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from check_efficiency_gate import matrix


class MatrixAdmissionTests(unittest.TestCase):
    def rows(self):
        return [(('a',),dict(repeat=r,warmup=r<0)) for r in range(-2,10)] + [
                (('b',),dict(repeat=r,warmup=r<0)) for r in range(-2,10)]

    def test_all_disclosed_cells_and_rounds_are_required(self):
        matrix(self.rows(),[('a',),('b',)],10,2)

    def test_duplicate_cannot_replace_a_missing_client_round(self):
        rows=self.rows();rows[-1]=copy.deepcopy(rows[0])
        with self.assertRaisesRegex(ValueError,'missing or duplicated'):
            matrix(rows,[('a',),('b',)],10,2)

    def test_warmups_cannot_be_silently_promoted_to_measurements(self):
        rows=self.rows();rows[0][1]['warmup']=False
        with self.assertRaisesRegex(ValueError,'warmup classification'):
            matrix(rows,[('a',),('b',)],10,2)


if __name__=='__main__':unittest.main()
