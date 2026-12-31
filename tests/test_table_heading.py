"""Header recovery requires the same real grid, two distinct columns and the original key."""
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_desktop_table import make,inspect,spec,tables
from viewport_words import Span


def caption(first='Count',second='Ratio'):
    return [[Span(first,(210,37,60,20))],[Span(second,(370,38,60,19))]]


class Columns(unittest.TestCase):
    def setUp(self):
        self.picture=make()
        self.cols=spec()['columns']
        self.g=Mock()
        self.g.binding=NS(target=NS(app='word'))
        self.g.screen.return_value=(self.picture,'stable')
        self.g.lang='ko'
        self.g.last_caret=()
        patch.object(tables.time,'sleep').start()
        self.addCleanup(patch.stopall)

    def test_navigation_from_interior_header_gives_same_key_bounds(self):
        a=caption()
        bounds,view=tables.from_headings([a,a],self.cols,self.picture,self.picture)
        self.assertEqual(view,inspect(self.picture))
        self.assertEqual(view.cell(0,0),(26,21,191,75))
        self.assertEqual(bounds,(210,37,60,20))

    def test_partial_columns_and_inconsistent_positions_fail(self):
        a=caption()
        self.assertIsNone(tables.from_headings([a,a[:1]],self.cols,self.picture,self.picture))
        shifted=caption()
        shifted[0][0]=Span('Count',(212,100,60,20))
        with self.assertRaisesRegex(ValueError,'TEXT_NEEDS_REVIEW'):
            tables.from_headings([a,shifted],self.cols,self.picture,self.picture)
        with self.assertRaisesRegex(ValueError,'TABLE_HEADERS_MISALIGNED'):
            tables.from_headings([shifted,shifted],self.cols,self.picture,self.picture)

    def test_same_column_for_two_different_labels_is_ambiguous(self):
        both=caption()
        both[1][0]=Span('Ratio',(275,35,53,20))
        with self.assertRaisesRegex(ValueError,'TABLE_HEADERS_MISALIGNED'):
            tables.from_headings([both,both],self.cols,self.picture,self.picture)

    def test_missing_key_cannot_be_substituted_with_other_columns(self):
        a=caption()
        with patch.object(tables,'decode_pair',return_value=(a,a)),\
             patch.object(tables,'checked_labels',return_value=set()) as key,\
             self.assertRaisesRegex(ValueError,'TABLE_KEY_NOT_FOUND'):
            tables.discover(self.g,'District',self.cols)
        key.assert_called_once()
        self.assertEqual(key.call_args.args[2],{(0,0):((26,21,191,75),'District')})

    def test_visible_crop_confirmation_still_required(self):
        a=caption()
        with patch.object(tables,'decode_pair',return_value=(a,a)),\
             patch.object(tables,'checked_labels',return_value={(0,0)}):
            result=tables.discover(self.g,'District',self.cols)
        self.assertTrue(result[-1])
        self.assertEqual(result[-3],inspect(self.picture))

    def test_changed_image_restarts_discovery_without_an_old_label(self):
        self.g.screen.side_effect=[(self.picture,v) for v in ('a','a','b','b')]
        k=[[Span('District',(65,37,55,19))]]
        with patch.object(tables,'decode_pair',side_effect=[(k,[]),(k,k)]) as read:
            result=tables.discover(self.g,'District',self.cols)
        self.assertFalse(result[-1])
        self.assertEqual(result[-2],1)
        self.assertEqual(read.call_count,2)

    def test_no_fallback_after_permission_or_cancellation(self):
        for error in ('ESC_STOPPED','ACCESS_DENIED','REQUEST_CANCELLED','USER_ACTIVE','TARGET_CHANGED'):
            self.g.exact.side_effect=ValueError(error)
            with patch.object(tables,'decode_pair',return_value=(caption(),caption())),\
                 patch.object(tables,'from_headings') as alternative,self.assertRaisesRegex(ValueError,error):
                tables.discover(self.g,'District',self.cols)
            alternative.assert_not_called()


if __name__=='__main__':unittest.main()
