import json
import unittest
from dataclasses import replace
from soulshot.model import Project
from soulshot.resolutions import parse


class ResolutionTests(unittest.TestCase):
    def test_menu_and_aspect(self):
        text = '# comment\n"1920 1080 1" "HDTV 1080"\n"_separator_" "---"\n"720 576 1.422" "PAL 16:9 anamorphic"'
        self.assertEqual(parse(text), [('HDTV 1080',1920,1080,1.0),None,
                                      ('PAL 16:9 anamorphic',720,576,1.422)])

    def test_invalid_entries_do_not_break_menu(self):
        self.assertEqual(parse('"broken\n"0 20 1" "zero"\n"20 20 nan" "bad"'), [])

    def test_custom_preset(self):
        self.assertEqual(parse('"1080 1920 1" "My vertical" # note'),
                         [('My vertical',1080,1920,1.0)])

    def test_old_config_defaults_to_square_pixels(self):
        data = json.loads(Project('Demo','$HIP/render').dumps())
        data.pop('pixel_aspect')
        self.assertEqual(Project.loads(json.dumps(data)).pixel_aspect,1.0)

    def test_aspect_roundtrip_and_validation(self):
        project = Project('Demo','$HIP/render',pixel_aspect=1.422)
        self.assertEqual(Project.loads(project.dumps()).pixel_aspect,1.422)
        for value in (0,-1,True,float('nan'),float('inf')):
            with self.subTest(value=value), self.assertRaises(ValueError):
                replace(project,pixel_aspect=value).validate()
