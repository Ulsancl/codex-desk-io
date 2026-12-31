"""Sign and error-bar ambiguity tests using procedural shapes. No OS fonts needed."""
from pathlib import Path
import sys
from unittest import TestCase
from unittest.mock import patch

from PIL import Image,ImageDraw,ImageOps

root=Path(__file__).resolve().parents[1]/'skills'/'jarvis-io'
sys.path[:0]=[str(root/'scripts'),str(root/'windows/scripts')]
import web_symbol,web_vision

B=[6,6,58,20]


def picture(shape='separate'):
    image=Image.new('RGB',(72,34),'white')
    draw=ImageDraw.Draw(image)
    color='#16317a'
    draw.rectangle([8,12,21,13],fill=color)
    if shape!='equal':draw.rectangle([14 if shape!='offset' else 9,7,15 if shape!='offset' else 10,
                                       24 if shape=='joined' else 19],fill=color)
    if shape!='plus':draw.rectangle([8,23,21,24],fill=color)
    draw.rectangle([26,8,34,24],outline=color,width=2)
    draw.rectangle([38,23,39,24],fill=color)
    draw.rectangle([45,8,47,24],fill=color)
    draw.rectangle([55,8,57,24],fill=color)
    if shape=='extra':draw.rectangle([10,21,18,21],fill=color)
    return image


def words(value):return [{'words':[{'text':value}]}]


def check(left,right,shape='separate'):
    first=[{'text':left,'box':B}]
    second=[{'text':right,'box':B}]
    initial=web_vision.reconcile(first,second)
    return web_symbol.inspect_labels(initial,second,picture(shape),web_vision.similar,web_vision._NUMBER)


class Symbols(TestCase):
    def test_two_contrast_checks_in_both_polarities(self):
        im=picture()
        self.assertIsNotNone(web_symbol.split(im,B))
        self.assertIsNotNone(web_symbol.split(ImageOps.invert(im),B))

    def test_connected_stroke_is_not_a_plus_minus(self):
        for mode in ('equal','plus','joined','offset','extra'):
            with self.subTest(mode=mode):
                self.assertIsNone(web_symbol.split(picture(mode),B))

    def test_sign_is_never_guessed_from_the_word_alone(self):
        with patch('local_ocr.paired_words') as ocr:
            for mode in ('joined','equal','plus'):
                result=check('土0.11','土0.11',mode)
                self.assertEqual(result['agreeing_numbers'],0)
                self.assertFalse(result['words'][0]['numeric'])
            ocr.assert_not_called()

    def test_three_matching_magnitudes_with_independent_sign_evidence(self):
        with patch('local_ocr.paired_words',return_value=(words('0.11'),words('0.11'))) as ocr:
            result=check('士0.11','xO11')
        self.assertEqual(result['words'][0]['text'],'±0.11')
        self.assertEqual(result['words'][0]['value_kind'],'plus_minus')
        self.assertEqual(result['agreeing_numbers'],1)
        self.assertTrue(result['words'][0]['confirmed_by_shape'])
        ocr.assert_called_once()

    def test_no_punctuation_repair_or_reference_inference(self):
        for a,b in [('011','0.11'),('0.12','0.12'),('0.11','0.1')]:
            with self.subTest(readings=(a,b)),patch('local_ocr.paired_words',return_value=(words(a),words(b))):
                result=check('土0.11','mildly unclear')
                self.assertEqual(result['agreeing_numbers'],0)

    def test_two_whole_image_magnitudes_in_conflict(self):
        with patch('local_ocr.paired_words') as ocr:
            for alternate in ['士0.17','x011']:
                result=check('土0.11',alternate)
                self.assertEqual(result['agreeing_numbers'],0)
            ocr.assert_not_called()

    def test_horizontal_line_that_looks_like_a_minus_requires_review(self):
        for a,b in [('10.09','-10.09'),('−13.5','13.5'),('±1','+1')]:
            with self.subTest(values=(a,b)):
                r=check(a,b)
                self.assertEqual(r['words'][0]['review_reason'],'SIGN_CONFLICT')
                self.assertEqual(r['words'][0]['candidates'],[a,b])
                self.assertFalse(r['words'][0]['numeric'] or r['words'][0]['agreement'])
                self.assertEqual(r['sign_review']['conflicts'],1)

    def test_no_change_to_agreed_signed_scalar(self):
        result=check('-3.25','-3.25')
        self.assertEqual(result['agreeing_numbers'],1)
        self.assertEqual(result['words'][0]['text'],'-3.25')

    def test_size_and_crop_limits(self):
        for box in ([0,0,16,6],[8,10,3000,220],[40,18,55,11]):
            self.assertIsNone(web_symbol.split(picture(),box))
