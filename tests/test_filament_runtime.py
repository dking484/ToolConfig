# The module inside a small fake Klipper: sensors, tool commands, the
# runout countdown and the print check.
import importlib.util
import json
import os
import shlex
import tempfile
import unittest

_path = os.path.join(os.path.dirname(__file__), '..', 'klipper', 'extras',
                     'filament_manager.py')
_spec = importlib.util.spec_from_file_location('filament_manager_rt', _path)
ts = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ts)


class GError(Exception):
    pass


class GCmd:
    def __init__(self, gcode, cmd, line, params):
        self.gcode, self.cmd, self.line, self.params = gcode, cmd, line, params

    def get_command(self):
        return self.cmd

    def get_commandline(self):
        return self.line

    def get_command_parameters(self):
        return self.params

    def get(self, name, default=Exception):
        if name in self.params:
            return self.params[name]
        if default is Exception:
            raise GError('missing ' + name)
        return default

    def get_int(self, name, default=Exception, minval=None):
        v = self.get(name, default)
        return None if v is None else int(v)

    def get_float(self, name, default=Exception, minval=None):
        return float(self.get(name, default))

    def respond_info(self, msg):
        self.gcode.out.append(msg)

    def respond_raw(self, msg):
        self.gcode.out.append(msg)

    def error(self, msg):
        return GError(msg)


class GCode:
    def __init__(self):
        self.cmds, self.out, self.log = {}, [], []
        self.gcode_help = {}

    def register_command(self, name, fn, desc=None):
        old = self.cmds.pop(name, None)
        if fn is not None:
            self.cmds[name] = fn
        return old

    def create_gcode_command(self, cmd, line, params):
        return GCmd(self, cmd, line, params)

    def run_script(self, script):
        for line in script.splitlines():
            line = line.strip()
            if not line:
                continue
            parts = shlex.split(line)
            cmd = parts[0].upper()
            params = {}
            for p in parts[1:]:
                if '=' in p:
                    k, v = p.split('=', 1)
                    params[k.upper()] = v
                else:
                    params[p[0].upper()] = p[1:]
            self.log.append(line)
            fn = self.cmds.get(cmd)
            if fn:
                fn(GCmd(self, cmd, line, params))

    run_script_from_command = run_script

    def respond_info(self, msg):
        self.out.append(msg)

    def respond_raw(self, msg):
        self.out.append(msg)


class Reactor:
    NOW, NEVER = 0., 9e99

    def __init__(self):
        self.t = 100.
        self.callbacks = []

    def monotonic(self):
        return self.t

    def register_timer(self, fn):
        return fn

    def update_timer(self, timer, when):
        pass

    def register_callback(self, fn):
        self.callbacks.append(fn)

    def run_callbacks(self):
        while self.callbacks:
            self.callbacks.pop(0)(self.t)


class Heater:
    def __init__(self):
        self.target = 0.

    def get_status(self, eventtime):
        return {'target': self.target}


class Heaters:
    def set_temperature(self, heater, temp, wait=False):
        heater.target = temp


class Extruder:
    def __init__(self, name):
        self.name = name
        self.nozzle_diameter = 0.4
        self.last_position = 0.
        self.heater = Heater()

    def get_heater(self):
        return self.heater


class Helper:
    def __init__(self):
        self.filament_present = True
        self.runout_pause = True
        self.runout_gcode = 'PAUSE'

    def note_filament_present(self, eventtime, present):
        if present == self.filament_present:
            return
        self.filament_present = present


class Sensor:
    def __init__(self):
        self.runout_helper = Helper()


class Tool:
    def __init__(self, n):
        self.tool_number = n
        self.extruder_name = 'extruder%d' % n if n else 'extruder'


class Toolchanger:
    def __init__(self, n):
        self.tools = {i: Tool(i) for i in range(n)}
        self.active_tool = self.tools[0]


class Stats:
    state = 'standby'

    def get_status(self, eventtime):
        return {'state': self.state}


class Template:
    def __init__(self, text):
        self.text = text

    def create_template_context(self):
        return {}

    def render(self, ctx):
        return self.text.format(**ctx.get('params', {}))


class Macro:
    def load_template(self, config, name, default):
        return Template(config.opts.get(name, default))


class Config:
    def __init__(self, printer, opts):
        self.printer, self.opts = printer, opts

    def get_printer(self):
        return self.printer

    def get(self, name, default=None):
        return self.opts.get(name, default)

    def getfloat(self, name, default=None, minval=None):
        return float(self.opts.get(name, default))

    def getboolean(self, name, default=None):
        return bool(self.opts.get(name, default))

    def get_prefix_options(self, prefix):
        return [k for k in self.opts if k.startswith(prefix)]


class Printer:
    def __init__(self, tmp, tools=4):
        self.reactor = Reactor()
        self.gcode = GCode()
        self.tc = Toolchanger(tools)
        self.stats = Stats()
        self.sd = type('SD', (), {'sdcard_dirname': tmp})()
        self.objects = {'gcode': self.gcode, 'toolchanger': self.tc,
                        'print_stats': self.stats, 'heaters': Heaters(),
                        'virtual_sdcard': self.sd, 'gcode_macro': Macro()}
        for t in self.tc.tools.values():
            self.objects[t.extruder_name] = Extruder(t.extruder_name)
            self.objects['filament_switch_sensor FS%d' % t.tool_number] = \
                Sensor()
            self.objects['filament_motion_sensor FM%d' % t.tool_number] = \
                Sensor()
        self.handlers = {}
        self.cfg = os.path.join(tmp, 'printer.cfg')

    def get_reactor(self):
        return self.reactor

    def lookup_object(self, name, default=Exception):
        if name in self.objects:
            return self.objects[name]
        if default is Exception:
            raise KeyError(name)
        return default

    def lookup_objects(self, module):
        return [(k, v) for k, v in self.objects.items()
                if k.startswith(module + ' ')]

    def load_object(self, config, name):
        return self.objects[name]

    def register_event_handler(self, name, fn):
        self.handlers[name] = fn

    def get_start_args(self):
        return {'config_file': self.cfg}

    def ext(self, n):
        return self.objects['extruder%d' % n if n else 'extruder']

    def sensor(self, n):
        return self.objects['filament_switch_sensor FS%d' % n].runout_helper

    def motion(self, n):
        return self.objects['filament_motion_sensor FM%d' % n].runout_helper


ORCA = """; HEADER_BLOCK_START
; filament: 1,2
; HEADER_BLOCK_END
G28
; filament_type = PLA;PLA
; filament_colour = #FFFFFF;#000000
; nozzle_diameter = 0.4,0.4
"""


SIGN = """; filament: 1,2,3
T0
; filament_type = PLA;PLA;PLA
; filament_colour = #FFFFFF;#000000;#FF8000
; nozzle_diameter = 0.4,0.4,0.4
"""


class Runtime(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.p = Printer(self.tmp)
        self.picked = []
        g = self.p.gcode
        for n in range(4):
            g.register_command('T%d' % n,
                               lambda gcmd, n=n: self._select(n))
        g.register_command('M104', lambda gcmd: self.temps.append(
            (gcmd.get_int('T', None), gcmd.get_float('S', 0.))))
        g.register_command('M109', lambda gcmd: None)
        g.register_command('PAUSE', lambda gcmd: self.paused.append(True))
        g.register_command('SDCARD_PRINT_FILE', self._start_file)
        g.register_command('PRINT_START', lambda gcmd: self.starts.append(
            dict(gcmd.get_command_parameters())))
        self.temps, self.paused, self.starts, self.files = [], [], [], []
        self.ts = ts.FilamentManager(Config(self.p, {
            'switch_after_gcode': 'AFTER {FROM} {TO}'}))
        self.p.handlers['klippy:connect']()
        self.p.handlers['klippy:ready']()
        self.own_gcode = self.p.sensor(0).runout_gcode
        self.g('FM_SETTINGS ENABLE=1')
        with open(os.path.join(self.tmp, 'job.gcode'), 'w') as f:
            f.write(ORCA)

    def _select(self, n):
        self.picked.append(n)
        self.p.tc.active_tool = self.p.tc.tools[n]

    def _start_file(self, gcmd):
        self.files.append(gcmd.get('FILENAME'))
        self.p.stats.state = 'printing'

    def g(self, script):
        self.p.gcode.run_script(script)

    def tick(self):
        self.ts._tick(self.p.reactor.t)
        self.p.reactor.run_callbacks()

    def set_slots(self):
        self.g('FM_SET_SLOT T=0 MATERIAL=PLA COLOR=FFFFFF TUBE=600')
        self.g('FM_SET_SLOT T=1 MATERIAL=PLA COLOR=000000 TUBE=600')
        self.g('FM_SET_SLOT T=2 MATERIAL=PETG COLOR=FF8000 TUBE=600')
        self.g('FM_SET_SLOT T=3 MATERIAL=PLA COLOR=101010 TUBE=600')

    def test_runout_takeover_and_save(self):
        self.assertIsNone(self.p.sensor(0).runout_gcode)
        self.assertFalse(self.p.sensor(0).runout_pause)
        self.set_slots()
        with open(os.path.join(self.tmp, 'filament_manager.json')) as f:
            data = json.load(f)
        self.assertEqual(data['slots']['3']['color'], '101010')

    def test_check_passes_and_prints(self):
        self.set_slots()
        self.g('SDCARD_PRINT_FILE FILENAME=job.gcode')
        self.assertEqual(self.files, ['job.gcode'])
        self.assertEqual(self.ts.map, {})

    def test_check_prompts_then_remaps(self):
        self.set_slots()
        self.g('FM_SET_SLOT T=1 COLOR=FF0000')  # red; the file wants black
        self.g('SDCARD_PRINT_FILE FILENAME=job.gcode')
        self.assertEqual(self.files, [])
        out = '\n'.join(self.p.gcode.out)
        self.assertIn('action:prompt_show', out)
        self.assertIn('FM_MAP=1:3', out)
        self.g('SDCARD_PRINT_FILE FILENAME="job.gcode" FM_CONFIRM=1 '
                 'FM_MAP=1:3')
        self.assertEqual(self.files, ['job.gcode'])
        self.assertEqual(self.ts.map, {1: 3})
        # PRINT_START keeps real tools but starts on the mapped one
        self.g('PRINT_START TOOL=1 BED_TEMP=60')
        self.assertEqual(self.starts[-1]['TOOL'], '3')
        self.g('T1')
        self.assertEqual(self.picked[-1], 3)
        self.g('M104 T1 S215')
        self.assertEqual(self.temps[-1], (3, 215.))
        self.g('T0')
        self.assertEqual(self.picked[-1], 0)
        # print ends: map cleared
        self.p.stats.state = 'complete'
        self.tick()
        self.assertEqual(self.ts.map, {})
        self.g('T1')
        self.assertEqual(self.picked[-1], 1)

    def test_countdown_then_switch(self):
        self.set_slots()
        self.g('SDCARD_PRINT_FILE FILENAME=job.gcode')
        self.g('T1')
        self.p.ext(1).heater.target = 220.
        self.p.ext(1).last_position = 1000.
        self.p.sensor(1).note_filament_present(self.p.reactor.t, False)
        self.assertEqual(self.ts._remaining(1), 550.)
        self.assertEqual(self.p.ext(3).heater.target, 220.)  # preheated
        self.p.ext(1).last_position = 1400.
        self.tick()
        self.assertEqual(self.picked[-1], 1)  # still printing with T1
        self.assertEqual(self.ts.get_status(0)['slots']['1']['remaining'],
                         150)
        self.p.ext(1).last_position = 1551.
        self.tick()
        self.assertEqual(self.picked[-1], 3)
        self.assertEqual(self.ts.map, {1: 3})
        self.assertEqual(self.p.ext(1).heater.target, 0.)
        log = self.p.gcode.log
        self.assertIn('TEMPERATURE_WAIT SENSOR=extruder3 MINIMUM=217.0', log)
        self.assertEqual(log[-1], 'AFTER 1 3')
        self.assertFalse(self.paused)
        # The slicer's next T1 goes to T3 too
        self.g('T0')
        self.g('T1')
        self.assertEqual(self.picked[-1], 3)

    def test_countdown_without_backup_pauses(self):
        self.set_slots()
        self.g('FM_SET_SLOT T=3 MATERIAL=ABS')
        self.g('SDCARD_PRINT_FILE FILENAME=job.gcode')
        self.g('T1')
        self.p.ext(1).last_position = 0.
        self.p.sensor(1).note_filament_present(self.p.reactor.t, False)
        self.p.ext(1).last_position = 549.
        self.tick()
        self.assertFalse(self.paused)
        self.p.ext(1).last_position = 551.
        self.tick()
        self.assertTrue(self.paused)
        # loading it again clears the runout
        self.p.sensor(1).note_filament_present(self.p.reactor.t, True)
        self.assertIsNone(self.ts._remaining(1))

    def test_idle_tool_runout_moves_work_at_once(self):
        self.set_slots()
        self.g('SDCARD_PRINT_FILE FILENAME=job.gcode')
        self.g('T0')
        self.p.ext(1).heater.target = 170.
        self.p.sensor(1).note_filament_present(self.p.reactor.t, False)
        self.assertEqual(self.ts.map, {1: 3})
        self.assertEqual(self.p.ext(3).heater.target, 170.)
        self.assertEqual(self.p.ext(1).heater.target, 0.)
        self.g('T1')
        self.assertEqual(self.picked[-1], 3)

    def test_no_tube_length_switches_at_once(self):
        self.set_slots()
        self.g('FM_SET_SLOT T=1 TUBE=0')
        self.g('SDCARD_PRINT_FILE FILENAME=job.gcode')
        self.g('T1')
        self.p.sensor(1).note_filament_present(self.p.reactor.t, False)
        self.tick()
        self.assertEqual(self.picked[-1], 3)

    def test_runout_outside_print_is_just_noted(self):
        self.set_slots()
        self.p.sensor(2).note_filament_present(self.p.reactor.t, False)
        self.assertEqual(self.ts.get_status(0)['slots']['2']['present'],
                         False)
        self.assertFalse(self.paused)
        self.g('FM_CHECK FILENAME=job.gcode')
        self.assertTrue(self.ts.check['ok'])  # the file doesn't use T2

    def test_tool_empty_before_print_uses_backup(self):
        self.set_slots()
        self.p.sensor(1).filament_present = False  # empty since startup
        self.g('SDCARD_PRINT_FILE FILENAME=job.gcode')
        self.assertEqual(self.files, [])  # the check stops it
        self.g('SDCARD_PRINT_FILE FILENAME=job.gcode FM_CONFIRM=1')
        self.g('T1')
        self.assertEqual(self.picked[-1], 3)

    def test_startup_readings_are_quiet(self):
        h = self.p.sensor(0)
        h.filament_present = False  # before the first reading
        out = len(self.p.gcode.out)
        h.note_filament_present(self.p.reactor.t, True)
        self.assertEqual(len(self.p.gcode.out), out)
        self.assertEqual(self.ts.events, [])

    def test_test_runout_command(self):
        self.set_slots()
        self.g('SDCARD_PRINT_FILE FILENAME=job.gcode')
        self.g('T1')
        self.g('FM_TEST_RUNOUT T=1')
        self.assertIsNotNone(self.ts._remaining(1))
        self.g('FM_TEST_RUNOUT T=1 EMPTY=0')
        self.assertIsNone(self.ts._remaining(1))

    def test_matches_lists_loaded_matches(self):
        self.set_slots()
        st = self.ts.get_status(0)['slots']
        self.assertEqual(st['1']['matches'], [3])
        self.assertEqual(st['3']['matches'], [1])
        self.assertEqual(st['0']['matches'], [])
        self.assertEqual(st['1']['backup_tool'], 3)
        # an empty tool can't reload anything
        self.p.sensor(3).note_filament_present(self.p.reactor.t, False)
        self.assertEqual(self.ts.get_status(0)['slots']['1']['matches'],
                         [])

    def test_no_backup_pauses_instead(self):
        self.set_slots()
        self.g('FM_SET_SLOT T=1 BACKUP=NONE')
        self.g('SDCARD_PRINT_FILE FILENAME=job.gcode')
        self.g('T1')
        self.p.ext(1).last_position = 0.
        self.p.sensor(1).note_filament_present(self.p.reactor.t, False)
        self.assertEqual(self.p.ext(3).heater.target, 0.)  # not preheated
        self.assertIn('T1 has no backup set', self.ts.events[-1]['text'])
        self.p.ext(1).last_position = 551.
        self.tick()
        self.assertTrue(self.paused)
        self.assertEqual(self.picked[-1], 1)

    def test_backup_resets_on_filament_change(self):
        self.set_slots()
        self.g('FM_SET_SLOT T=1 BACKUP=NONE')
        # other edits keep it off
        self.g('FM_SET_SLOT T=1 MATERIAL=PLA COLOR=000000 NAME= TUBE=650')
        self.assertEqual(self.ts.slots[1]['backup'], 'none')
        # a different filament turns it back on
        self.g('FM_SET_SLOT T=1 COLOR=111111')
        self.assertEqual(self.ts.slots[1]['backup'], 'auto')
        # so does loading a new spool after a runout
        self.g('FM_SET_SLOT T=1 BACKUP=NONE')
        self.p.sensor(1).note_filament_present(self.p.reactor.t, False)
        self.assertEqual(self.ts.slots[1]['backup'], 'none')
        self.p.sensor(1).note_filament_present(self.p.reactor.t, True)
        self.assertEqual(self.ts.slots[1]['backup'], 'auto')
        with open(os.path.join(self.tmp, 'filament_manager.json')) as f:
            self.assertEqual(json.load(f)['slots']['1']['backup'], 'auto')

    def _sign(self):
        with open(os.path.join(self.tmp, 'sign.gcode'), 'w') as f:
            f.write(SIGN)

    def test_odd_one_out_prompt_and_pending(self):
        self._sign()
        self.g('FM_SET_SLOT T=0 MATERIAL=PLA COLOR=000000')
        self.g('FM_SET_SLOT T=1 MATERIAL=PLA COLOR=5E30EB')
        self.g('FM_SET_SLOT T=2 MATERIAL=PLA COLOR=FFFFFF')
        self.g('FM_SET_SLOT T=3 MATERIAL=ABS COLOR=FF8000')
        n = len(self.p.gcode.out)
        self.g('SDCARD_PRINT_FILE FILENAME=sign.gcode')
        out = '\n'.join(self.p.gcode.out[n:])
        self.assertEqual(self.files, [])
        self.assertIn('T2 wants', out)
        self.assertIn('not loaded, T1 (', out)
        self.assertIn('FM_MAP=0:2,1:0,2:1|primary', out)
        self.assertIn('Choose the tools|FM_PICK START=1', out)
        self.assertTrue(self.ts.get_status(0)['check']['pending'])
        self.g('FM_CLOSE_PROMPT')
        self.assertFalse(self.ts.get_status(0)['check']['pending'])

    def test_two_missing_asks_for_each_tool(self):
        self._sign()
        self.g('FM_SET_SLOT T=0 MATERIAL=PLA COLOR=000000')
        self.g('FM_SET_SLOT T=1 MATERIAL=PLA COLOR=5E30EB')
        self.g('FM_SET_SLOT T=2 MATERIAL=PLA COLOR=00FF00')
        n = len(self.p.gcode.out)
        self.g('SDCARD_PRINT_FILE FILENAME=sign.gcode')
        out = '\n'.join(self.p.gcode.out[n:])
        # Mainsail's prompt asks for a tool for each missing colour
        self.assertIn('choose a tool (1 of 2)', out)
        self.assertIn('T0 wants', out)
        self.assertIn('FM_PICK T=0 TOOL=2|', out)
        self.assertTrue(self.ts.check['pending'])
        self.g('FM_PICK T=0 TOOL=2')
        out = self.p.gcode.out[-20:]
        self.assertTrue(any('choose a tool (2 of 2)' in x for x in out))
        self.assertTrue(any('T2 wants' in x for x in out))
        self.g('FM_PICK T=2 TOOL=1')
        out = chr(10).join(self.p.gcode.out[-20:])
        self.assertIn('print with these tools?', out)
        self.assertIn('(another colour)', out)
        self.assertIn('Print|SDCARD_PRINT_FILE FILENAME="sign.gcode" '
                      'FM_CONFIRM=1 FM_MAP=0:2,1:0,2:1|primary', out)
        self.assertEqual(self.files, [])
        self.g('SDCARD_PRINT_FILE FILENAME="sign.gcode" FM_CONFIRM=1 '
               'FM_MAP=0:2,1:0,2:1')
        self.assertEqual(self.files, ['sign.gcode'])
        self.assertFalse(self.ts.check['pending'])
        self.assertIsNone(self.ts.picking)
        self.assertEqual(self.ts.map, {0: 2, 1: 0, 2: 1})

    def _run_out(self, n):
        self.p.ext(n).last_position = 0.
        self.p.sensor(n).note_filament_present(self.p.reactor.t, False)
        self.p.ext(n).last_position = 551.
        self.tick()

    def test_another_colour_only_when_chosen(self):
        self.set_slots()
        self.g('FM_SET_SLOT T=3 COLOR=FFFFFF')  # T1 is black
        self.g('FM_SET_SLOT T=1 BACKUP=3')
        st = self.ts.get_status(0)['slots']['1']
        self.assertEqual(st['backup_tool'], 3)
        self.assertEqual(st['matches'], [])
        self.g('SDCARD_PRINT_FILE FILENAME=job.gcode')
        self.g('T1')
        self._run_out(1)
        self.assertEqual(self.picked[-1], 3)

    def test_another_colour_pauses_by_default(self):
        self.set_slots()
        self.g('FM_SET_SLOT T=3 COLOR=FFFFFF')
        self.g('SDCARD_PRINT_FILE FILENAME=job.gcode')
        self.g('T1')
        self._run_out(1)
        self.assertTrue(self.paused)
        self.assertEqual(self.picked[-1], 1)

    def test_always_pause(self):
        self.set_slots()
        self.g('FM_SETTINGS USE_BACKUP=0')
        self.g('SDCARD_PRINT_FILE FILENAME=job.gcode')
        self.g('T1')
        self._run_out(1)
        self.assertTrue(self.paused)
        self.assertEqual(self.picked[-1], 1)

    def test_chosen_backup_ends_with_its_filament(self):
        self.set_slots()
        self.g('FM_SET_SLOT T=1 BACKUP=0')
        self.g('FM_SET_SLOT T=0 COLOR=00FF00')  # T0 got another spool
        self.assertEqual(self.ts.slots[1]['backup'], 'auto')
        with self.assertRaises(GError):
            self.g('FM_SET_SLOT T=1 BACKUP=1')
        self.g('FM_SET_SLOT T=1 BACKUP=2')  # PETG can't stand in for PLA
        self.assertIsNone(self.ts._find_backup(1))

    def test_off_leaves_everything_alone(self):
        self.assertEqual(self.own_gcode, 'PAUSE')
        self.set_slots()
        self.g('FM_SETTINGS ENABLE=0')
        self.assertEqual(self.p.sensor(0).runout_gcode, 'PAUSE')
        self.assertTrue(self.p.sensor(0).runout_pause)
        self.g('FM_SET_SLOT T=1 COLOR=FF0000')
        self.g('SDCARD_PRINT_FILE FILENAME=job.gcode')  # no print check
        self.assertEqual(self.files, ['job.gcode'])
        self.g('T1')
        self._run_out(1)
        self.assertEqual(self.picked[-1], 1)
        self.assertEqual(self.ts.runout, {})
        self.assertFalse(self.paused)

    def test_not_switched_during_a_print(self):
        self.p.stats.state = 'printing'
        with self.assertRaises(GError):
            self.g('FM_SETTINGS ENABLE=0')

    def test_fed_directly_and_chosen_sensor(self):
        self.set_slots()
        self.p.sensor(0).filament_present = False
        self.g('FM_SET_SLOT T=0 SENSOR=NONE')
        st = self.ts.get_status(0)['slots']['0']
        self.assertIsNone(st['present'])
        self.assertIsNone(st['remaining'])
        self.assertEqual(self.p.sensor(0).runout_gcode, 'PAUSE')
        self.g('SDCARD_PRINT_FILE FILENAME=job.gcode')
        self.assertEqual(self.files, ['job.gcode'])  # not "no filament"
        # T1 on T2's sensor
        self.g('FM_SET_SLOT T=1 SENSOR=FS2')
        self.g('T1')
        self.p.sensor(2).note_filament_present(self.p.reactor.t, False)
        self.assertIn(1, self.ts.runout)
        with self.assertRaises(GError):
            self.g('FM_SET_SLOT T=1 SENSOR=FS9')

    def _second(self):
        p = Printer(self.tmp)
        return p, ts.FilamentManager(Config(p, {}))

    def test_off_by_default_and_toolslots_import(self):
        os.remove(os.path.join(self.tmp, 'filament_manager.json'))
        self.assertFalse(self._second()[1].settings['enabled'])
        with open(os.path.join(self.tmp, 'tool_slots.json'), 'w') as f:
            json.dump({'settings': {'margin': 70}, 'slots': {
                '1': {'material': 'PLA', 'color': '000000',
                      'tube_length': 900, 'auto_reload': False}}}, f)
        m = self._second()[1]
        self.assertTrue(m.settings['enabled'])
        self.assertEqual(m.settings['margin'], 70.)
        self.assertEqual(m.slots[1]['tube_length'], 900.)
        self.assertEqual(m.slots[1]['backup'], 'none')

    def test_stays_off_next_to_toolslots(self):
        p, m = self._second()
        p.objects['tool_slots'] = object()
        p.handlers['klippy:connect']()
        before = dict(p.gcode.cmds)
        p.handlers['klippy:ready']()
        self.assertEqual(m.get_status(0)['conflict'], 'tool_slots')
        self.assertEqual(before, p.gcode.cmds)
        self.assertEqual(p.sensor(0).runout_gcode, 'PAUSE')

    def _printing_t1(self):
        self.set_slots()
        self.g('SDCARD_PRINT_FILE FILENAME=job.gcode')
        self.g('T1')
        self.p.ext(1).last_position = 100.

    def test_motion_sensor_found_by_name(self):
        st = self.ts.get_status(0)['slots']['1']
        self.assertEqual(st['sensor'], 'filament_switch_sensor FS1')
        self.assertEqual(st['motion'], 'filament_motion_sensor FM1')
        self.assertIsNone(self.p.motion(1).runout_gcode)
        self.g('FM_SET_SLOT T=1 MOTION=NONE')
        self.assertEqual(self.p.motion(1).runout_gcode, 'PAUSE')

    def test_jam_pauses_after_confirm(self):
        self._printing_t1()
        self.p.motion(1).note_filament_present(self.p.reactor.t, False)
        self.p.ext(1).last_position = 105.
        self.tick()
        self.assertFalse(self.paused)   # not confirmed yet
        self.p.ext(1).last_position = 111.
        self.tick()
        self.assertTrue(self.paused)
        self.assertTrue(self.ts.get_status(0)['slots']['1']['jam'])
        self.p.motion(1).note_filament_present(self.p.reactor.t, True)
        self.assertFalse(self.ts.get_status(0)['slots']['1']['jam'])

    def test_jam_warn_only(self):
        self.g('FM_SETTINGS JAM=WARN')
        self._printing_t1()
        self.p.motion(1).note_filament_present(self.p.reactor.t, False)
        self.p.ext(1).last_position = 120.
        self.tick()
        self.assertFalse(self.paused)
        self.assertIn('warning only', self.ts.events[-1]['text'])

    def test_tail_between_sensors_is_a_runout(self):
        self._printing_t1()
        self.p.motion(1).note_filament_present(self.p.reactor.t, False)
        self.p.ext(1).last_position = 104.
        self.p.sensor(1).note_filament_present(self.p.reactor.t, False)
        self.p.ext(1).last_position = 120.
        self.tick()
        self.assertFalse(self.paused)
        self.assertEqual(self.ts.jams, set())
        self.assertIn(1, self.ts.runout)

    def test_motion_ignored_after_runout(self):
        self._printing_t1()
        self.p.sensor(1).note_filament_present(self.p.reactor.t, False)
        self.p.motion(1).note_filament_present(self.p.reactor.t, False)
        self.assertEqual(self.ts.stalled, {})
        self.p.ext(1).last_position = 300.
        self.tick()
        self.assertFalse(self.paused)  # 550 mm countdown still running

    def test_idle_tool_motion_ignored(self):
        self._printing_t1()
        self.p.motion(2).note_filament_present(self.p.reactor.t, False)
        self.assertEqual(self.ts.stalled, {})

    def test_test_jam_command(self):
        self._printing_t1()
        self.g('FM_TEST_RUNOUT T=1 SENSOR=MOTION')
        self.tick()
        self.assertTrue(self.paused)

    def test_per_tool_margin(self):
        self.set_slots()
        self.g('FM_SET_SLOT T=1 MARGIN=100')
        self.g('SDCARD_PRINT_FILE FILENAME=job.gcode')
        self.g('T1')
        self.p.ext(1).last_position = 0.
        self.p.sensor(1).note_filament_present(self.p.reactor.t, False)
        self.assertEqual(self.ts._remaining(1), 500.)
        self.g('FM_SET_SLOT T=1 MARGIN=')
        self.assertEqual(self.ts._remaining(1), 550.)
        self.g('FM_SET_SLOT T=1 MARGIN=20 MATERIAL=PETG')
        self.assertEqual(self.ts.slots[1]['margin'], 20.)

    def test_bypass_silences_sensors(self):
        self._printing_t1()
        self.g('FM_SET_SLOT T=1 BYPASS=1')
        for h in (self.p.sensor(1), self.p.motion(1)):
            self.assertIsNone(h.runout_gcode)
            self.assertFalse(h.runout_pause)
        st = self.ts.get_status(0)['slots']['1']
        self.assertEqual(st['sensor'], '')
        self.assertEqual(st['sensor_found'], 'filament_switch_sensor FS1')
        self.p.sensor(1).note_filament_present(self.p.reactor.t, False)
        self.p.motion(1).note_filament_present(self.p.reactor.t, False)
        self.p.ext(1).last_position = 2000.
        self.tick()
        self.assertFalse(self.paused)
        self.assertEqual(self.ts.runout, {})
        self.g('FM_SET_SLOT T=1 MATERIAL=PETG')
        self.assertTrue(self.ts.slots[1]['bypass'])
        self.g('FM_SET_SLOT T=1 BYPASS=0')
        self.assertEqual(self.ts.sensors[1], 'filament_switch_sensor FS1')

    def test_bypass_lets_an_empty_tool_print(self):
        self.set_slots()
        self.p.sensor(0).filament_present = False
        self.g('FM_SET_SLOT T=0 BYPASS=1')
        self.g('SDCARD_PRINT_FILE FILENAME=job.gcode')
        self.assertEqual(self.files, ['job.gcode'])
        self.g('T0')
        self.assertEqual(self.picked[-1], 0)
        self.assertFalse(self.paused)


if __name__ == '__main__':
    unittest.main()
