import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch, call

spec = importlib.util.spec_from_file_location('power', Path(__file__).parents[1] / 'display-power.py')
power = importlib.util.module_from_spec(spec)
spec.loader.exec_module(power)


class PowerTests(unittest.TestCase):
    def test_hardware_off_persists_wake_addresses_before_cutting_ddc(self):
        config = {'main': 'DP-6', 'sides': ['DP-5', 'DP-4'], 'mainTint': 100, 'sideTint': 100,
                  'ddcPowerOffMonitors': ['DP-5', 'DP-4']}
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / 'power.json'
            off = []
            def fake_run(*args):
                if args[0] == 'ddcutil':
                    self.assertEqual(args[3:], ('--skip-ddc-checks', '--noverify', 'setvcp', 'D6', '5'))
                    saved = json.loads(state.read_text())
                    self.assertIn(args[2], saved.values())
                    off.append(args[2])
                return ''
            with patch.object(power, 'buses', return_value={'DP-4': '14', 'DP-5': '15'}), patch.object(power, 'run', side_effect=fake_run):
                power.apply_policy(config, 'sides', state)
            self.assertEqual(off, ['15', '14'])
            self.assertEqual(json.loads(state.read_text()), {'DP-5': '15', 'DP-4': '14'})

    def test_hardware_wake_uses_saved_buses_without_probing_off_monitors(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / 'brightness.json'
            hardware = Path(directory) / 'power.json'
            hardware.write_text('{"DP-5":"15","DP-4":"14"}')
            modes = {'15': 5, '14': 5}
            def fake_run(*args):
                if args[0] == 'hyprctl':
                    return ''
                bus = args[2]
                if 'setvcp' in args:
                    self.assertEqual(args[3:], ('--skip-ddc-checks', '--noverify', 'setvcp', 'D6', '1'))
                    modes[bus] = 1
                    return ''
                return 'VCP D6 SNC x%02x' % modes[bus]
            with patch.object(power, 'buses', side_effect=AssertionError('must not probe powered-off displays')), patch.object(power, 'run', side_effect=fake_run):
                power.apply('wake', 'DP-6', ['DP-5', 'DP-4'], state)
            self.assertEqual(modes, {'15': 1, '14': 1})
            self.assertFalse(hardware.exists())

    def test_failed_hardware_wake_retains_only_failed_output_for_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / 'brightness.json'
            hardware = Path(directory) / 'power.json'
            hardware.write_text('{"DP-5":"15","DP-4":"14"}')
            def fake_run(*args):
                if args[0] == 'ddcutil' and args[2] == '15':
                    raise subprocess.CalledProcessError(1, args)
                return 'VCP D6 SNC x01' if 'getvcp' in args else ''
            with patch.object(power, 'run', side_effect=fake_run), patch('sys.stderr'):
                power.apply('wake', 'DP-6', ['DP-5', 'DP-4'], state)
                # Failed legacy DDC recovery must not keep Service.qml's wake
                # barrier pending and prevent the next main/side deadline.
                power.apply_policy({'main': 'DP-6', 'sides': [], 'mainTint': 100, 'sideTint': 100}, 'main')
            self.assertEqual(json.loads(hardware.read_text()), {'DP-5': '15'})

    def test_hardware_off_failure_still_blanks_and_attempts_other_output(self):
        config = {'main': 'DP-6', 'sides': ['DP-5', 'DP-4'], 'mainTint': 100, 'sideTint': 100,
                  'ddcPowerOffMonitors': ['DP-5', 'DP-4']}
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / 'power.json'
            attempted = []
            def fake_run(*args):
                attempted.append(args)
                if args[0] == 'ddcutil' and args[2] == '15':
                    raise subprocess.CalledProcessError(1, args)
                return ''
            with patch.object(power, 'buses', return_value={'DP-5': '15', 'DP-4': '14'}), patch.object(power, 'run', side_effect=fake_run):
                with self.assertRaisesRegex(RuntimeError, 'DP-5'):
                    power.apply_policy(config, 'sides', state)
            self.assertEqual(sum(a[0] == 'hyprctl' for a in attempted), 2)
            self.assertIn(('ddcutil', '--bus', '14', '--skip-ddc-checks', '--noverify', 'setvcp', 'D6', '5'), attempted)
            self.assertEqual(json.loads(state.read_text()), {'DP-5': '15', 'DP-4': '14'})
            # Persist-before-write must not suppress retries after an uncertain
            # failure; powered-off buses cannot be rediscovered by probing.
            with patch.object(power, 'buses', side_effect=AssertionError('must reuse saved buses')), patch.object(power, 'run') as retry:
                power.apply_policy(config, 'sides', state)
            self.assertEqual([c.args[2] for c in retry.call_args_list if c.args[0] == 'ddcutil'], ['15', '14'])

    def test_policy_powers_off_only_expired_groups_at_100_percent(self):
        config = {'main': 'DP-6', 'sides': ['DP-5', 'DP-4'], 'mainTint': 40, 'sideTint': 100}
        with patch.object(power, 'run') as run:
            power.apply_policy(config, 'main')
            run.assert_not_called()
            power.apply_policy(config, 'sides')
            self.assertEqual(run.call_args_list, [
                call('hyprctl', 'dispatch', 'hl.dsp.dpms({ action = "disable", monitor = "DP-5" })'),
                call('hyprctl', 'dispatch', 'hl.dsp.dpms({ action = "disable", monitor = "DP-4" })')])

    def test_policy_partial_tint_does_not_change_hardware_brightness(self):
        with patch.object(power, 'run') as run:
            power.apply_policy({'main': 'DP-6', 'sides': ['DP-5'], 'mainTint': 0, 'sideTint': 90}, 'both')
            run.assert_not_called()

    def test_failed_dpms_still_attempts_other_side(self):
        with patch.object(power, 'run', side_effect=[subprocess.TimeoutExpired('hyprctl', 20), '']) as run:
            with self.assertRaisesRegex(RuntimeError, 'DP-5'):
                power.apply_policy({'main': 'DP-6', 'sides': ['DP-5', 'DP-4'], 'mainTint': 100, 'sideTint': 100}, 'sides')
            self.assertEqual(len(run.call_args_list), 2)

    def test_dpms_only_main_deadline_does_not_depend_on_side_hardware(self):
        config = {'main': 'DP-6', 'sides': ['DP-5', 'DP-4'],
                  'mainTint': 100, 'sideTint': 100, 'ddcPowerOffMonitors': []}
        with patch.object(power, 'buses', side_effect=AssertionError('DDC must not run')), patch.object(power, 'run') as run:
            power.apply_policy(config, 'main')
        run.assert_called_once_with('hyprctl', 'dispatch', 'hl.dsp.dpms({ action = "disable", monitor = "DP-6" })')

    def test_reconcile_only_reasserts_expired_awake_enabled_outputs(self):
        config = {'main': 'DP-6', 'sides': ['DP-5', 'DP-4'],
                  'mainTint': 100, 'sideTint': 100, 'ddcPowerOffMonitors': []}
        scenarios = [
            ('both', [{'name': 'DP-6', 'dpmsStatus': False}, {'name': 'DP-5', 'dpmsStatus': True}], ['DP-5']),
            ('main', [{'name': 'DP-6', 'dpmsStatus': True}, {'name': 'DP-5', 'dpmsStatus': True}], ['DP-6']),
            ('both', [{'name': 'DP-6', 'dpmsStatus': True}, {'name': 'DP-5', 'disabled': True, 'dpmsStatus': True}], ['DP-6']),
            ('sides', [{'name': 'DP-6', 'dpmsStatus': True}, {'name': 'DP-4', 'dpmsStatus': False}], []),
        ]
        for phase, monitors, expected in scenarios:
            with self.subTest(phase=phase, monitors=monitors):
                def fake_run(*args):
                    return json.dumps(monitors) if args[1] == '-j' else 'ok'
                with patch.object(power, 'run', side_effect=fake_run) as run:
                    power.reconcile_policy(config, phase)
                commands = [c.args[2] for c in run.call_args_list if c.args[1] == 'dispatch']
                self.assertEqual(commands, ['hl.dsp.dpms({ action = "disable", monitor = ' + json.dumps(name) + ' })' for name in expected])
        self.assertEqual(config['sides'], ['DP-5', 'DP-4'])

    def test_keep_link_outputs_stay_powered_at_full_tint(self):
        # Lenovos behind DP->HDMI adapters drop their link a few seconds after
        # DPMS off and come back lit; re-darkening them loops all night. They
        # stay powered under the 100% black overlay instead, never touching
        # DPMS or DDC, while the other outputs still power off.
        config = {'main': 'DP-6', 'sides': ['DP-5', 'DP-4'], 'mainTint': 100, 'sideTint': 100,
                  'ddcPowerOffMonitors': ['DP-5'], 'keepLinkMonitors': ['DP-5', 'DP-4']}
        with patch.object(power, 'buses', side_effect=AssertionError('DDC must not run')), patch.object(power, 'run') as run:
            power.apply_policy(config, 'sides')
            run.assert_not_called()
            power.apply_policy(config, 'both')
        run.assert_called_once_with('hyprctl', 'dispatch', 'hl.dsp.dpms({ action = "disable", monitor = "DP-6" })')

    def test_reconcile_never_redarkens_keep_link_outputs(self):
        config = {'main': 'DP-6', 'sides': ['DP-5', 'DP-4'], 'mainTint': 100, 'sideTint': 100,
                  'ddcPowerOffMonitors': [], 'keepLinkMonitors': ['DP-5', 'DP-4']}
        monitors = [{'name': 'DP-6', 'dpmsStatus': False}, {'name': 'DP-5', 'dpmsStatus': True},
                    {'name': 'DP-4', 'dpmsStatus': True}]
        def fake_run(*args):
            return json.dumps(monitors) if args[1] == '-j' else 'ok'
        with patch.object(power, 'run', side_effect=fake_run) as run:
            power.reconcile_policy(config, 'both')
        self.assertEqual([c for c in run.call_args_list if c.args[1] == 'dispatch'], [])

    def test_disable_outputs_go_off_only_once_every_output_is_dark(self):
        # The Lenovos drop their link after DPMS off and Hyprland relights them
        # when they return. A disabled output stays off through link drops, but
        # a monitor daemon re-applies its profile (re-enabling them) while any
        # display is lit. So they come off only once the main has gone dark,
        # after it, and until then stay lit under the black overlay.
        config = {'main': 'DP-6', 'sides': ['DP-5', 'DP-4'], 'mainTint': 100, 'sideTint': 100,
                  'ddcPowerOffMonitors': [], 'disableMonitors': ['DP-5', 'DP-4']}
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / 'power.json'
            journal = Path(directory) / 'disabled.json'
            commands = []
            def fake_run(*args):
                if args[1] == 'eval':
                    self.assertIn(json.loads(args[2].split('output = ')[1].split(',')[0]), json.loads(journal.read_text()))
                commands.append(args[1:])
                return 'ok'
            with patch.object(power, 'run', side_effect=fake_run):
                power.apply_policy(config, 'sides', state)
                self.assertEqual(commands, [])
                power.apply_policy(config, 'both', state)
            self.assertEqual(commands, [
                ('dispatch', 'hl.dsp.dpms({ action = "disable", monitor = "DP-6" })'),
                ('eval', 'hl.monitor({ output = "DP-5", disabled = true })'),
                ('eval', 'hl.monitor({ output = "DP-4", disabled = true })')])
            self.assertEqual(json.loads(journal.read_text()), ['DP-5', 'DP-4'])

    def test_disable_outputs_stay_lit_while_the_main_stays_lit(self):
        config = {'main': 'DP-6', 'sides': ['DP-5', 'DP-4'], 'mainTint': 40, 'sideTint': 100,
                  'disableMonitors': ['DP-5', 'DP-4']}
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(power, 'run') as run:
                power.apply_policy(config, 'both', Path(directory) / 'power.json')
            run.assert_not_called()

    def test_wake_lights_main_before_restoring_disabled_outputs(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / 'brightness.json'
            journal = Path(directory) / 'disabled.json'
            journal.write_text('["DP-5", "DP-4"]')
            with patch.object(power, 'run', return_value='ok') as run:
                power.apply('wake', 'DP-6', ['DP-5', 'DP-4'], state)
            self.assertEqual(run.call_args_list, [
                call('hyprctl', 'dispatch', 'hl.dsp.dpms({ action = "enable" })'),
                call('hyprctl', 'reload')])
            self.assertFalse(journal.exists())
            with patch.object(power, 'run', return_value='ok') as run:
                power.apply('wake', 'DP-6', ['DP-5', 'DP-4'], state)
            run.assert_called_once_with('hyprctl', 'dispatch', 'hl.dsp.dpms({ action = "enable" })')

    def test_failed_restore_keeps_the_journal_for_the_next_wake(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / 'brightness.json'
            journal = Path(directory) / 'disabled.json'
            journal.write_text('["DP-5"]')
            def fake_run(*args):
                if args[1] == 'reload':
                    raise subprocess.CalledProcessError(1, args)
                return 'ok'
            with patch.object(power, 'run', side_effect=fake_run):
                with self.assertRaises(RuntimeError):
                    power.apply('wake', 'DP-6', ['DP-5'], state)
            self.assertTrue(journal.exists())

    def test_reconcile_disables_a_relit_output_again_but_not_a_disabled_one(self):
        config = {'main': 'DP-6', 'sides': ['DP-5', 'DP-4'], 'mainTint': 100, 'sideTint': 100,
                  'ddcPowerOffMonitors': [], 'disableMonitors': ['DP-5', 'DP-4']}
        monitors = [{'name': 'DP-6', 'dpmsStatus': False}, {'name': 'DP-5', 'dpmsStatus': True},
                    {'name': 'DP-4', 'disabled': True, 'dpmsStatus': False}]
        with tempfile.TemporaryDirectory() as directory:
            def fake_run(*args):
                return json.dumps(monitors) if args[1] == '-j' else 'ok'
            with patch.object(power, 'run', side_effect=fake_run) as run:
                power.reconcile_policy(config, 'both', Path(directory) / 'power.json')
        self.assertEqual([c.args[1:] for c in run.call_args_list if c.args[1] != '-j'],
                         [('eval', 'hl.monitor({ output = "DP-5", disabled = true })')])

    def test_main_and_sides_can_both_power_off(self):
        with patch.object(power, 'run') as run:
            power.apply_policy({'main': 'DP-6', 'sides': ['DP-5', 'DP-4'], 'mainTint': 100, 'sideTint': 100}, 'both')
            self.assertEqual(len(run.call_args_list), 3)

    def test_connector_mapping_skips_invalid(self):
        text = 'Display 1\n I2C bus: /dev/i2c-14\n DRM connector: card2-DP-4\n\nInvalid display\n I2C bus: /dev/i2c-18\n DRM connector: card2-DP-4\n\nDisplay 2\n I2C bus: /dev/i2c-16\n DRM connector: card2-DP-6\n'
        with patch.object(power, 'run', return_value=text):
            self.assertEqual(power.buses(), {'DP-4': '14', 'DP-6': '16'})

    def test_invalid_detection_falls_back_to_working_brightness_bus(self):
        text = 'Invalid display\n I2C bus: /dev/i2c-18\n DRM connector: card2-DP-4\n\nInvalid display\n I2C bus: /dev/i2c-14\n DRM connector: card2-DP-4\n\nInvalid display\n I2C bus: /dev/i2c-16\n DRM connector: card2-DP-6\n'
        with patch.object(power, 'run', return_value=text), patch.object(power, 'brightness', side_effect=[ValueError('bad bus'), 100, 100]):
            self.assertEqual(power.buses(), {'DP-4': '14', 'DP-6': '16'})

    def test_off_only_main(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(power, 'run') as run:
            power.apply('off', 'DP-5', ['DP-4', 'DP-6'], Path(directory) / 'state')
            run.assert_called_once_with('hyprctl', 'dispatch', 'hl.dsp.dpms({ action = "disable", monitor = "DP-5" })')

    def test_both_dim_to_zero_and_restore_independent_values(self):
        values = {'14': 73, '16': 91}

        def fake_run(*args):
            if args[0] == 'hyprctl':
                return ''
            bus = args[2]
            if args[3] == 'getvcp':
                return f'VCP 10 C {values[bus]} 100'
            values[bus] = int(args[5])
            return ''

        with tempfile.TemporaryDirectory() as directory, patch.object(power, 'buses', return_value={'DP-4': '14', 'DP-6': '16'}), patch.object(power, 'run', side_effect=fake_run) as run:
            state = Path(directory) / 'state'
            power.apply('dim', 'DP-5', ['DP-4', 'DP-6'], state)
            self.assertEqual(values, {'14': 0, '16': 0})
            self.assertEqual(json.loads(state.read_text()), {'DP-4': 73, 'DP-6': 91})
            power.apply('dim', 'DP-5', ['DP-4', 'DP-6'], state)
            self.assertEqual(json.loads(state.read_text()), {'DP-4': 73, 'DP-6': 91})
            power.apply('wake', 'DP-5', ['DP-4', 'DP-6'], state)
            self.assertEqual(values, {'14': 73, '16': 91})
            self.assertFalse(state.exists())
            self.assertIn(call('ddcutil', '--bus', '14', 'setvcp', '10', '0'), run.call_args_list)
            self.assertIn(call('ddcutil', '--bus', '16', 'setvcp', '10', '0'), run.call_args_list)

    def test_missing_output_retains_restore_state_and_reports_failure(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(power, 'buses', return_value={}), patch.object(power, 'run'):
            state = Path(directory) / 'state'
            state.write_text('{"DP-4": 73}')
            with self.assertRaisesRegex(RuntimeError, 'DP-4'):
                power.apply('wake', 'DP-5', ['DP-4'], state)
            self.assertTrue(state.exists())

    def test_first_monitor_failure_still_attempts_second(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(power, 'buses', return_value={'DP-4': '14', 'DP-6': '16'}), patch.object(power, 'brightness', return_value=100), patch.object(power, 'set_brightness', side_effect=[subprocess.TimeoutExpired('ddcutil', 20), None]) as set_value:
            state = Path(directory) / 'state'
            with self.assertRaisesRegex(RuntimeError, 'DP-4'):
                power.apply('dim', 'DP-5', ['DP-4', 'DP-6'], state)
            self.assertEqual(set_value.call_args_list, [call('14', 0), call('16', 0)])
            self.assertEqual(json.loads(state.read_text()), {'DP-4': 100, 'DP-6': 100})

    def test_readback_mismatch_is_not_success(self):
        with patch.object(power, 'run'), patch.object(power, 'brightness', return_value=10):
            with self.assertRaisesRegex(ValueError, 'expected 0'):
                power.set_brightness('14', 0)

    def test_persistent_restore_after_fresh_process(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / 'brightness.json'
            with patch.object(power, 'buses', return_value={'DP-4': '14', 'DP-6': '16'}), patch.object(power, 'brightness', side_effect=[73, 91]), patch.object(power, 'set_brightness'):
                power.apply('dim', 'DP-5', ['DP-4', 'DP-6'], state)
            fresh = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(fresh)
            with patch.object(fresh, 'buses', return_value={'DP-4': '14', 'DP-6': '16'}), patch.object(fresh, 'run'), patch.object(fresh, 'set_brightness') as restore:
                fresh.apply('wake', 'DP-5', ['DP-4', 'DP-6'], state)
                self.assertEqual(restore.call_args_list, [call('14', 73), call('16', 91)])
                self.assertFalse(state.exists())

    def test_runtime_state_migration(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / 'persistent.json'
            legacy = Path(directory) / 'legacy.json'
            legacy.write_text('{"DP-4": 73}')
            power.migrate_state(state, legacy)
            self.assertEqual(json.loads(state.read_text()), {'DP-4': 73})
            self.assertFalse(legacy.exists())
            self.assertFalse(state.with_suffix('.tmp').exists())

    def test_migration_never_overwrites_existing_restore_values(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / 'persistent.json'
            legacy = Path(directory) / 'legacy.json'
            state.write_text('{"DP-4": 73}')
            legacy.write_text('{"DP-4": 0}')
            power.migrate_state(state, legacy)
            self.assertEqual(json.loads(state.read_text()), {'DP-4': 73})

    def test_failed_restore_preserves_values_for_next_attempt(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(power, 'buses', return_value={'DP-4': '14'}), patch.object(power, 'run'), patch.object(power, 'set_brightness', side_effect=ValueError('readback failed')):
            state = Path(directory) / 'persistent.json'
            state.write_text('{"DP-4": 73}')
            with self.assertRaises(RuntimeError):
                power.apply('wake', 'DP-5', ['DP-4'], state)
            self.assertEqual(json.loads(state.read_text()), {'DP-4': 73})

    def test_malformed_brightness_is_not_success(self):
        with patch.object(power, 'run', return_value='invalid'):
            with self.assertRaises(ValueError):
                power.brightness('14')


    def test_enable_wakes_only_named_outputs_that_are_present(self):
        monitors = json.dumps([
            {'name': 'DP-6', 'disabled': False, 'dpmsStatus': False},
            {'name': 'DP-4', 'disabled': False, 'dpmsStatus': False},
            {'name': 'DP-5', 'disabled': True, 'dpmsStatus': False},
        ])
        calls = []
        def fake_run(*args):
            calls.append(args)
            return monitors if args[1] == '-j' else ''
        with tempfile.TemporaryDirectory() as directory, patch.object(power, 'run', side_effect=fake_run):
            power.enable_outputs(['DP-5', 'DP-4'], Path(directory) / 'power.json')
        dispatched = [args[2] for args in calls if args[1] == 'dispatch']
        # The main output stays dark; a disabled or missing side is skipped.
        self.assertEqual(dispatched, ['hl.dsp.dpms({ action = "enable", monitor = "DP-4" })'])

    def test_enable_restores_hardware_power_only_for_named_outputs(self):
        with tempfile.TemporaryDirectory() as directory:
            hardware = Path(directory) / 'power.json'
            hardware.write_text('{"DP-6":"16","DP-4":"14"}')
            woken = []
            def fake_run(*args):
                if args[0] == 'hyprctl':
                    return json.dumps([{'name': 'DP-4'}, {'name': 'DP-6'}]) if args[1] == '-j' else ''
                if args[-2:] == ('D6', '1'):
                    woken.append(args[2])
                return 'VCP D6 SNC x01'
            with patch.object(power, 'run', side_effect=fake_run):
                power.enable_outputs(['DP-4'], hardware)
            self.assertEqual(woken, ['14'])
            self.assertEqual(json.loads(hardware.read_text()), {'DP-6': '16'})

    def test_off_mode_policy_leaves_keep_link_sides_powered(self):
        config = {'main': 'DP-6', 'sides': ['DP-5', 'DP-4'], 'mainTint': 100, 'sideTint': 100,
                  'ddcPowerOffMonitors': [], 'keepLinkMonitors': ['DP-5', 'DP-4']}
        calls = []
        with patch.object(power, 'run', side_effect=lambda *a: calls.append(a) or ''):
            power.apply_policy(config, 'both')
        self.assertEqual([a[2] for a in calls], ['hl.dsp.dpms({ action = "disable", monitor = "DP-6" })'])

    def test_enable_restores_disabled_sides_before_waking_them(self):
        with tempfile.TemporaryDirectory() as directory:
            hardware = Path(directory) / 'power.json'
            journal = Path(directory) / 'disabled.json'
            journal.write_text('["DP-5", "DP-4"]')
            calls = []
            def fake_run(*args):
                calls.append(args)
                if args[1] == '-j':
                    # After the reload the sides are back as enabled outputs.
                    return json.dumps([{'name': 'DP-6'}, {'name': 'DP-5'}, {'name': 'DP-4'}])
                return ''
            with patch.object(power, 'run', side_effect=fake_run), patch.object(power.time, 'sleep'):
                power.enable_outputs(['DP-5', 'DP-4'], hardware)
            self.assertEqual(calls[0], ('hyprctl', 'reload'))
            self.assertFalse(journal.exists())
            dispatched = [a[2] for a in calls if a[1] == 'dispatch']
            self.assertEqual(dispatched, ['hl.dsp.dpms({ action = "enable", monitor = "DP-5" })',
                                          'hl.dsp.dpms({ action = "enable", monitor = "DP-4" })'])

    def test_enable_leaves_unrelated_disabled_outputs_alone(self):
        with tempfile.TemporaryDirectory() as directory:
            journal = Path(directory) / 'disabled.json'
            journal.write_text('["HDMI-A-1"]')
            calls = []
            def fake_run(*args):
                calls.append(args)
                return json.dumps([{'name': 'DP-4'}]) if args[1] == '-j' else ''
            with patch.object(power, 'run', side_effect=fake_run):
                power.enable_outputs(['DP-4'], Path(directory) / 'power.json')
            self.assertNotIn(('hyprctl', 'reload'), calls)
            self.assertTrue(journal.exists())

    def test_off_mode_disables_link_dropping_sides_once_all_dark(self):
        config = {'main': 'DP-6', 'sides': ['DP-5', 'DP-4'], 'mainTint': 100, 'sideTint': 100,
                  'ddcPowerOffMonitors': [], 'keepLinkMonitors': [], 'disableMonitors': ['DP-5', 'DP-4']}
        with tempfile.TemporaryDirectory() as directory:
            calls = []
            with patch.object(power, 'run', side_effect=lambda *a: calls.append(a) or ''):
                power.apply_policy(config, 'both', Path(directory) / 'power.json')
            self.assertEqual(calls[0][2], 'hl.dsp.dpms({ action = "disable", monitor = "DP-6" })')
            self.assertEqual([a[2] for a in calls if a[1] == 'eval'],
                             ['hl.monitor({ output = "DP-5", disabled = true })',
                              'hl.monitor({ output = "DP-4", disabled = true })'])

    def test_sides_awake_never_disables_sides(self):
        # sides-awake sets the side tint to 0, so "every output dark" never holds.
        config = {'main': 'DP-6', 'sides': ['DP-5', 'DP-4'], 'mainTint': 100, 'sideTint': 0,
                  'ddcPowerOffMonitors': [], 'keepLinkMonitors': [], 'disableMonitors': ['DP-5', 'DP-4']}
        calls = []
        with patch.object(power, 'run', side_effect=lambda *a: calls.append(a) or ''):
            power.apply_policy(config, 'both')
        self.assertEqual([a[2] for a in calls], ['hl.dsp.dpms({ action = "disable", monitor = "DP-6" })'])

    def test_enable_rewakes_sides_a_monitor_daemon_puts_back_to_sleep(self):
        with tempfile.TemporaryDirectory() as directory:
            journal = Path(directory) / 'disabled.json'
            journal.write_text('["DP-4"]')
            # Re-added DP-4 is put back to sleep once, then stays lit.
            states = iter([True, False, True, True, True, True, True, True])
            calls = []
            def fake_run(*args):
                calls.append(args)
                if args[1] == '-j':
                    return json.dumps([{'name': 'DP-6', 'dpmsStatus': False}, {'name': 'DP-4', 'dpmsStatus': next(states)}])
                return ''
            with patch.object(power, 'run', side_effect=fake_run), patch.object(power.time, 'sleep'):
                power.enable_outputs(['DP-4'], Path(directory) / 'power.json')
            dispatched = [a[2] for a in calls if a[1] == 'dispatch']
            self.assertEqual(dispatched, ['hl.dsp.dpms({ action = "enable", monitor = "DP-4" })'] * 2)
            self.assertFalse(any('DP-6' in a[2] for a in calls if a[1] == 'dispatch'))

if __name__ == '__main__':
    unittest.main()
