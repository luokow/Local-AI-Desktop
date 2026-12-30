"""Offline checks for the real mask builder and compositor. No model invocation."""
import sys
from pathlib import Path
from unittest import TestCase, main

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src/QwenLocalChat.WinUI/ImageHost'))
import reference


def square(lo,hi):
    return [dict(x=x,y=y) for x,y in ((lo,lo),(lo,hi),(hi,hi),(hi,lo))]


outer, hole, refill = square(.12,.88), square(.25,.75), square(.4,.6)
area = dict(polygons=[outer,refill], excludedPolygons=[hole],
            strokes=[dict(polygon=p,subtract=sub) for p,sub in [(outer,False),(hole,True),(refill,False)]])


class AreaTests(TestCase):
    def test_connected_pixel_centres(self):
        # Compare the actual covered pixels, including the missing corner of the L.
        for vertices, expected in [
            ([(0,0),(4,0),(4,3),(0,3)], {(x,y) for y in range(3) for x in range(4)}),
            ([(252,253),(256,253),(256,256),(252,256)],
             {(x,y) for y in range(253,256) for x in range(252,256)}),
            ([(0,0),(2,0),(2,2),(5,2),(5,4),(0,4)],
             {(x,y) for y in range(4) for x in range(5) if x < 2 or y >= 2}),
            ([(0,0),(2,0),(2,3),(4,3),(4,0),(6,0),(6,5),(0,5)],
             {(x,y) for y in range(5) for x in range(6) if x < 2 or x >= 4 or y >= 3}),
        ]:
            with self.subTest(vertices=vertices):
                poly = [dict(x=x/256,y=y/256) for x,y in vertices]
                stroke = dict(polygon=poly,subtract=False,pixelEdges=True)
                mask = reference.make_mask(dict(polygons=[poly],strokes=[stroke],feather=0),(256,256))
                actual = {(i%256,i//256) for i,v in enumerate(mask.tobytes()) if v}
                self.assertEqual(actual,expected)
                output,counts = reference.compose(Image.new('L',mask.size,0),Image.new('L',mask.size,255),mask,0)
                self.assertEqual(output.getchannel('R').tobytes(),mask.tobytes())
                self.assertEqual(counts['changed'],len(expected))

    def test_identical_legacy_and_manual_points_still_include_endpoints(self):
        poly = [dict(x=x/256,y=y/256) for x,y in [(0,0),(4,0),(4,3),(0,3)]]
        manual = dict(polygon=poly,subtract=False)
        for strokes in (None,[manual],[dict(manual,pixelEdges=False)]):
            mask = reference.make_mask(dict(polygons=[poly],strokes=strokes,feather=0),(256,256))
            self.assertEqual(mask.getbbox(),(0,0,5,4))
            self.assertEqual(mask.histogram()[255],20)

    def test_mixed_strokes_and_protection(self):
        poly = [dict(x=x/256,y=y/256) for x,y in [(0,0),(4,0),(4,3),(0,3)]]
        manual = dict(polygon=poly,subtract=False)
        erase = dict(polygon=poly,subtract=True,pixelEdges=True)
        refill = [dict(x=x/256,y=y/256) for x,y in [(0,0),(2,0),(2,2),(0,2)]]
        mixed = dict(polygons=[poly,refill],excludedPolygons=[poly],feather=0,
                     strokes=[manual,erase,dict(polygon=refill,subtract=False,pixelEdges=True)])
        for protect in (False,True):
            mask = reference.make_mask(dict(mixed,protect=protect),(256,256))
            self.assertEqual(mask.histogram()[0 if protect else 255],12)  # 20 - 12 + 4
            for pos,inside in [((1,1),True),((2,1),False),((4,1),True),((1,3),True),((5,3),False)]:
                self.assertEqual(mask.getpixel(pos)==255,inside != protect)

    def test_scaled_marker_half_pixel_ties_and_feather(self):
        # The 512 x 384 preview scales by 1.5. Centres on the left and top
        # edges are included, centres on the right and bottom are excluded.
        poly = [dict(x=x/512,y=y/384) for x,y in [(1,1),(5,1),(5,5),(1,5)]]
        stroke = dict(polygon=poly,subtract=False,pixelEdges=True)
        size = (768,576)
        for feather in (0,2/576):
            edit = dict(polygons=[poly],strokes=[stroke],feather=feather)
            mask = reference.make_mask(edit,size)
            self.assertEqual(mask.getbbox(),(1,1,7,7))
            self.assertEqual(mask.histogram()[255],36)
            self.assertEqual(reference.feather_pixels(edit,size),0 if not feather else 2)

    def test_manual_diagonal_is_not_a_marker(self):
        triangle = [dict(x=0,y=0),dict(x=1,y=0),dict(x=0,y=1)]
        stroke = dict(polygon=triangle,subtract=False)
        edit = dict(polygons=[triangle],strokes=[stroke])
        self.assertEqual(reference.make_mask(edit,(5,5)).histogram()[255],15)
        with self.assertRaisesRegex(ValueError,'手动圈选'):
            reference.make_mask(dict(edit,strokes=[dict(stroke,pixelEdges=True)]),(5,5))

    def test_invalid_marker_flag_does_not_change_a_valid_rectangle(self):
        for bad in ('false',1,None):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError,'手动圈选'):
                stroke = dict(polygon=outer,subtract=False,pixelEdges=bad)
                reference.make_mask(dict(polygons=[outer],strokes=[stroke]),(101,101))

    def test_order_and_protection(self):
        size = (101,101)
        original = Image.new('RGBA',size,(90,89,88,0))
        raw = Image.new('RGBA',size,(230,11,12,255))
        for invert in (False,True):
            mask = reference.make_mask(dict(area,protect=invert),size)
            for x,inside in [(0,False),(20,True),(30,False),(50,True)]:
                self.assertEqual(mask.getpixel((x,x))==255, inside!=invert)
            for fuzz in [0,2,8]:
                output,counts = reference.compose(original,raw,mask,fuzz)
                for y in range(size[1]):
                    for x in range(size[0]):
                        if not mask.getpixel((x,y)):
                            self.assertEqual(output.getpixel((x,y)),original.getpixel((x,y)))
                self.assertEqual(counts['outsideChanged'],0)
                self.assertGreater(counts['changed'],0)
                self.assertEqual(counts['rawOutside'],counts['protected'])

    def test_bad_data(self):
        invalid = [dict(area,strokes=area['strokes'][:-1]),dict(area,protect='true'),dict(polygons=[square(-.1,.1)]),
                   dict(polygons=[outer],excludedPolygons=[outer]),dict(polygons=[outer],feather=.11),
                   dict(polygons=[outer],strokes=[dict(polygon=outer,subtract='false')])]
        for entry in invalid:
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                reference.make_mask(entry,(101,101))

    def test_legacy(self):
        self.assertEqual(reference.make_mask(dict(polygons=[outer]),(101,101)).getpixel((40,40)),255)
        self.assertEqual(reference.feather_pixels({},(101,101)),2)
        self.assertEqual(reference.feather_pixels(dict(feather=None),(101,101)),2)
        self.assertEqual(reference.feather_pixels(dict(feather=0),(101,101)),0)
        self.assertEqual(reference.feather_pixels(dict(feather=.05),(101,101)),5)


if __name__=='__main__':
    main()
