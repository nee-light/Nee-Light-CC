"""Offline resource API and isolated Qt wallet tests."""
import copy
import json
import tempfile
import threading
import time
import sys
import subprocess
import socket
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import test_native_client as native
from nee_core.protocol import CoreError, digest, request_id, decode
from nee_client import model, resource_cli as cli, resource_ipc as ipc
from nee_client.network import ClientError
from nee_client.controller import Job
from nee_client import resource_access as access
from nee_client.resource_service import perform

TEXT = '<img src="file:///unused">\r\n日本語 😀\u00a0終わり'


class Arguments(unittest.TestCase):
    def test_sample_commands_are_single_line_data(self):
        from nee_client.resource_settings import sample_command
        path = r"C:\My Keys\O'Neil $(abc); test.neelink"
        cmd = sample_command('production', path, 'status', '', False)
        self.assertIn("--key-file 'C:\\My Keys\\O''Neil $(abc); test.neelink' --network production", cmd)
        for mode in (False, True):
            for op, value in [('status',''),('help',''),('read','a'*32),('read','12'),('read','b'*64),('write',''),('file','')]:
                cmd = sample_command('test', path, op, value, mode)
                self.assertEqual(cmd.splitlines(), [cmd])
                self.assertIn('--resource-'+op, cmd)
                self.assertEqual('--key-file' in cmd, op != 'help')
                self.assertEqual('--output' in cmd, mode)
                if mode:
                    self.assertIn('$p.WaitForExit()', cmd)
                    self.assertIn('NewGuid()', cmd)
                    self.assertIn(r"$f = '.\output\nee-'", cmd)
                else:
                    self.assertNotIn(r'.\output', cmd)
                self.assertNotIn('ConvertFrom-Json',cmd)
                if not mode:
                    self.assertTrue(cmd.endswith('| Out-Host'))
            for invalid in ('key\nnext.neelink', 'key\r.neelink','key’.neelink','key".neelink','x.txt'):
                with self.assertRaises(CoreError):
                    sample_command('test', invalid, 'status', '', mode)
            with self.assertRaises(CoreError):
                sample_command('test', path, 'read', '1; help', mode)

    def test_output_directory_only_for_sample_path(self):
        from contextlib import chdir
        with tempfile.TemporaryDirectory() as tmp, chdir(tmp), patch.object(cli, 'standard_output', return_value=lambda _: None):
            folder = Path('output')
            self.assertEqual(cli.main(['--resource-help']), 0)
            self.assertFalse(folder.exists())
            self.assertEqual(cli.main(['--resource-help','--output','custom.json']), 0)
            self.assertTrue(Path('custom.json').is_file())
            self.assertFalse(folder.exists())
            self.assertEqual(cli.main(['--resource-help','--output','other/test.json']), 1)
            self.assertFalse(Path('other').exists())
            dest = folder/'nee-first.json'
            self.assertEqual(cli.main(['--resource-help','--output',str(dest)]), 0)
            self.assertEqual(json.loads(dest.read_bytes())['state'],'HELP')
            self.assertFalse(Path(dest.name).exists())
            self.assertEqual(cli.main(['--resource-help','--output',str(dest)]), 1)
            text = folder/'nee-second.txt'
            with patch.object(cli, 'execute', return_value=dict(state='COMMITTED',text=TEXT)):
                self.assertEqual(cli.main(['--resource-read','33','--text','--output',str(text)]), 0)
            self.assertEqual(text.read_bytes(), TEXT.encode('utf-8'))
            self.assertEqual(set(folder.iterdir()), {text, dest})

    def test_output_conflict_stops_before_posting(self):
        from contextlib import chdir
        with tempfile.TemporaryDirectory() as tmp, chdir(tmp), patch.object(cli,'standard_output',return_value=None):
            Path('output').write_bytes(b'keep')
            with patch.object(cli,'execute') as send:
                self.assertEqual(cli.main(['--resource-write',TEXT,'--output','output/nee-test.json']),1)
                send.assert_not_called()
            self.assertEqual(Path('output').read_bytes(),b'keep')
            self.assertFalse(Path('nee-test.json').exists())

    def test_formats_and_single_line_samples(self):
        from nee_client.resource_settings import sample_command, example_reply
        for save in (True, False):
            for flag in ('', '--pretty', '--text'):
                cmd = sample_command('test', 'my key.neelink', 'read', '33', save, flag)
                self.assertEqual(cmd.splitlines(), [cmd])
                self.assertNotIn('ConvertFrom-Json', cmd)
                if flag:
                    self.assertEqual(cmd.count(flag), 1)
                if save:
                    self.assertIn('.txt' if flag == '--text' else '.json', cmd)
                reply, details = example_reply('txid', flag)
                self.assertTrue(details)
                self.assertEqual(reply if flag == '--text' else json.loads(reply)['text'], 'Hello World!')
        for args in (['--resource-read','33','--text','--pretty'], ['--resource-read','33','--text','--text'],
                     ['--resource-help','--pretty','--pretty'], ['--resource-status','--text'],
                     ['--resource-write','abc','--text'], ['--resource-file','x','--text'],
                     ['--resource-write','--text'], ['--resource-read','33','--output','--text']):
            with self.assertRaises(CoreError):
                cli.parse(args)

    def test_json_modes_include_same_result_and_exit_code(self):
        for args, code in [(['--resource-help'],0), (['--resource-status'],1)]:
            results = []
            for flags in ([], ['--pretty']):
                data = []
                with patch.object(cli, 'standard_output', return_value=data.append):
                    self.assertEqual(cli.main(args + flags),code)
                self.assertEqual(data[0].count(b'\n') > 1, bool(flags))
                results.append(json.loads(data[0]))
            self.assertEqual(results[0],results[1])

    def test_verified_text_exact_utf8_no_added_newline(self):
        args = ['--resource-read','33','--text']
        result = dict(cli.receipt('fixture','1'*32,'COMMITTED',33,'2'*64),text=TEXT+'  ')
        with tempfile.TemporaryDirectory() as folder, patch.object(cli,'execute',return_value=result):
            out, err = [], []
            def emit(error=False):
                return (err if error else out).append
            with patch.object(cli, 'standard_output', side_effect=emit):
                self.assertEqual(cli.main(args), 0)
                self.assertEqual(out, [result['text'].encode('utf-8')])
                path = Path(folder)/'本文.txt'
                self.assertEqual(cli.main(args+['--output',str(path)]), 0)
                self.assertEqual(cli.main(args+['--output',str(path)]), 1)
                self.assertEqual(path.read_bytes(),out[0])
                self.assertEqual(json.loads(err[0])['error'],'OUTPUT_CREATE_FAILED')
                self.assertEqual(len(out),1)

    def test_no_body_or_file_for_pending_or_failed_reads(self):
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder)/'unused.txt'
            for result, code in [(cli.failure('LINK_DISABLED'),1), (cli.receipt('fixture','d'*32),2)]:
                out, err = [], []
                def emit(error=False):
                    return (err if error else out).append
                with patch.object(cli, 'execute',return_value=result), patch.object(cli,'standard_output',side_effect=emit):
                    self.assertEqual(cli.main(['--resource-read','1','--output',str(dest),'--text']),code)
                    self.assertFalse(dest.exists())
                    self.assertFalse(out)
                    self.assertEqual(json.loads(err[0])['state'],result['state'])

    def test_strict_mode_and_size(self):
        self.assertEqual(cli.parse(['--resource-write', '--self-check'])[1], '--self-check')
        self.assertEqual(cli.selector('1'*32), ('request', '1'*32))
        self.assertEqual(cli.selector('F'*64), ('hash', 'f'*64))
        for value in ('1/2', '-1', '漢字', '0x1', '01', str(2**63)):
            with self.assertRaises(CoreError):
                cli.selector(value)
        for args in (['--resource-write'], ['--resource-read', '12', '--yes'],
                     ['--resource-file', 'file', '--network', 'bad'], ['--resource-sign', 'a']):
            with self.assertRaises(CoreError):
                cli.parse(args)
        cli.validate_text('😀'*1024)
        for value in ('', 'a\x00b', '😀'*1024 + 'a'):
            with self.assertRaises(CoreError):
                cli.validate_text(value)

    def test_output_never_overwrites_or_submits_twice(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(cli, 'standard_output', return_value=None), patch.object(cli, 'execute') as call:
            path = Path(folder)/'receipt.json'
            args = ['--resource-write', TEXT, '--output', str(path)]
            call.return_value = cli.receipt('fixture', 'a'*32)
            self.assertEqual(cli.main(args), 2)
            self.assertEqual(cli.main(args), 1)
            self.assertEqual(cli.main(args[:2]), 1)
            self.assertEqual(json.loads(path.read_text(encoding='utf-8')), dict(call.return_value, success=False))
            call.assert_called_once()

    def test_utf8_file_pins_network_before_ipc(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'本文.txt'
            path.write_bytes(TEXT.encode('utf-8-sig'))
            with self.assertRaisesRegex(CoreError, 'LINK_KEY_REQUIRED'):
                cli.execute('--resource-file', path, {})
            target = dict(network='production')
            with patch.object(access, 'credential', return_value=(target, 1, 2)), patch.object(ipc, 'request') as send:
                with self.assertRaisesRegex(CoreError, 'WRONG_CHAIN'):
                    cli.execute('--resource-file', path, {'--key-file':'key','--network':'test'})
                cli.execute('--resource-file', path, {'--key-file':'key'})
                send.assert_called_once_with(target, 1, 2, 'write', TEXT, None)

    def test_split_and_coalesced_replies(self):
        frames = ipc.Frames()
        signed = ipc.frame(cli.receipt('net', 'c'*32, 'SIGNED'))
        final = cli.receipt('net', 'c'*32, 'COMMITTED', 7, 'b'*64)
        self.assertEqual(list(frames.feed(signed[:3])), [])
        self.assertEqual(list(frames.feed(signed[3:] + ipc.frame(final))), [decode(signed), final])
        with self.assertRaises(CoreError):
            list(frames.feed(b'x' * ipc.MAX_FRAME))

    def test_server_waits_for_whole_utf8_request(self):
        frames = ipc.Frames()
        data = dict(value=TEXT)
        raw = ipc.frame(data)
        split = raw.index('日'.encode())+1
        self.assertEqual(list(frames.feed(raw[:split])), [])
        self.assertEqual(list(frames.feed(raw[split:])), [data])


class GrantTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        for p in (patch.object(model, 'BASE', self.base),
                  patch.object(model.windows_crypto,'protect',side_effect=lambda b:b'test:'+b),
                  patch.object(model.windows_crypto,'unprotect',side_effect=lambda b:b[5:])):
            p.start()
            self.addCleanup(p.stop)
        self.target = dict(network='test', chain_id='fixture', account='actor')
        self.file = self.base/'key.neelink'
        self.state = access.issue(self.target, self.file)
        self.client = self.state['client']
        self.cancel = threading.Event()

    def enable(self, **kwargs):
        self.state['options'].update(enabled=True, **kwargs)
        access.save(self.state)

    def test_revocation_permissions_rotation_and_isolation(self):
        with self.assertRaisesRegex(CoreError,'LINK_DISABLED'):
            access.permit(self.target,self.client,'read')
        self.enable()
        access.permit(self.target,self.client,'read')
        for action in ('write','transfer','shop_buy','alias','key','manager_submit'):
            with self.assertRaises(CoreError):
                access.permit(self.target,self.client,action)
        for change in (dict(network='production'),dict(account='another'),dict(chain_id='other')):
            with self.assertRaises(CoreError):
                access.permit(dict(self.target,**change),self.client,'read')
        with self.assertRaises(CoreError):
            access.issue(self.target,self.file)
        new = access.issue(self.target,self.base/'new.neelink')
        self.assertNotEqual(new['client'], self.client)
        with self.assertRaises(CoreError):
            access.permit(self.target,self.client,'read')
        access.revoke(self.target)
        self.assertEqual(access.get(self.target)['client'], '')

    def test_challenge_bound_to_text_scope_and_operation(self):
        target, key, server = access.credential(self.file)
        nonce = '1'*64
        hello = ipc.envelope(access.private(self.state['server']),ipc.HELLO,
                             dict(challenge=nonce,scope=digest(target)))
        signed = ipc.prove(target,key,server,hello,'write',TEXT,'2'*32)
        self.assertEqual(ipc.authenticate(target,self.state,nonce,signed)['value'], TEXT)
        with self.assertRaises(CoreError):
            ipc.authenticate(target,self.state,'3'*64,signed)
        signed['body']['value'] += '!'
        with self.assertRaises(CoreError):
            ipc.authenticate(target,self.state,nonce,signed)
        signed['body']['op']='transfer'
        with self.assertRaises(CoreError):
            ipc.authenticate(target,self.state,nonce,ipc.envelope(key,ipc.REQUEST,signed['body']))

    def reserve(self, id, ordinal=1, fee='0', day='2026-12-18'):
        now=int(time.time())
        q=dict(timestamp=now,resets_at=now+3600,account='actor',chain_id='fixture',day=day,
               next_ordinal=ordinal,fee=fee)
        fresh=dict(resource_fee_quote=q,created_at=now,decimals=2)
        body=dict(actor='actor',chain_id='fixture',type='resource.write',resource=dict(payload=TEXT,
                  recipients=[],visibility='public'),data={'expected_fee':fee},request_id='b'*32,expires_at=now+3600)
        access.reserve(self.target,self.client,id*32,TEXT,fresh,body,self.cancel)
        self.assertEqual(body['expires_at'],now+3599)

    def test_account_limit_zero_budget_and_no_replay(self):
        self.enable(write=True)
        self.reserve('a',99)
        with self.assertRaisesRegex(CoreError,'CALL_ALREADY_USED'):
            self.reserve('a')
        with self.assertRaisesRegex(CoreError,'DAILY_WRITE_LIMIT'):
            self.reserve('b',100,'100')
        with self.assertRaisesRegex(CoreError,'DAILY_FEE_LIMIT'):
            self.reserve('b',2,'1')
        self.cancel.set()
        with self.assertRaisesRegex(CoreError,'CANCELLED'):
            self.reserve('c')
        self.assertEqual(access.get(self.target)['count'],1)
        self.assertNotIn(TEXT,access.location(self.target).read_bytes().decode())

    def test_unconfirmed_slots_in_addition_to_manual_writes(self):
        self.enable(write=True, limit=3)
        self.reserve('a', 1)
        with self.assertRaisesRegex(CoreError, 'DAILY_WRITE_LIMIT'):
            self.reserve('b', 3)
        state = access.get(self.target)
        access.confirm(state, dict(state='COMMITTED', txid='b'*32))
        access.save(state)
        self.reserve('b', 3)

    def test_budget_survives_rotation_and_resets_only_forward(self):
        self.enable(write=True,limit=1440,cents=210)
        self.reserve('a',121,'210')
        self.state=access.issue(self.target,self.base/'rotate.neelink')
        self.client=self.state['client']
        self.enable(write=True,limit=1440,cents=210)
        with self.assertRaisesRegex(CoreError,'DAILY_FEE_LIMIT'):
            self.reserve('b',122,'210')
        self.reserve('c',1,'0','2026-12-19')
        self.assertEqual(access.get(self.target)['spent'],0)
        with self.assertRaisesRegex(CoreError,'RESOURCE_FEE_STALE'):
            self.reserve('d')


class ReviewUI(unittest.TestCase):
    setUpClass = classmethod(native.NativeTests.setUpClass.__func__)
    setUp = native.NativeTests.setUp
    tearDown = native.NativeTests.tearDown
    configure_wallet = native.NativeTests.configure_wallet
    invoke = native.NativeTests.invoke
    cache = native.NativeTests.cache
    wait = native.NativeTests.wait

    def test_cancel_never_signs(self):
        self.configure_wallet()
        self.cache()
        with patch.object(self.w.controller, 'request') as request:
            dialog = self.w.open_manager_action('resource')
            dialog.text.setPlainText('manual')
            dialog.close()
            self.assertNotIn('manager_submit', [call.args[0] for call in request.call_args_list])

    def setup_link(self):
        self.configure_wallet()
        self.cache()
        self.c = self.w.controller
        self.c.settings['networks']['test'].update(chain_id='fixture',genesis_hash='a'*64,core_public_key='b'*64)
        self.target = access.current(self.c)
        self.file = model.BASE/'test.neelink'
        self.state = access.issue(self.target,self.file)
        self.state['options']['enabled'] = True
        access.save(self.state)

    def test_samples_use_confirmed_history_and_only_copy_text(self):
        self.setup_link()
        from nee_client import resource_settings as ui
        self.state['history'] = [
            dict(at=1, operation='write', state='RESERVED', txid='c'*32),
            dict(at=1, operation='read', state='COMMITTED', txid='b'*32, block_number=42)]
        access.save(self.state)
        with patch.object(ui.LinkSettings,'refresh'), patch.object(ui.LinkJob,'start_for') as start:
            ui.show_settings(self.w)
            self.app.processEvents()
            d = self.w.link_settings
            tabs = d.findChild(ui.QTabWidget)
            self.assertEqual(tabs.count(), 3)
            tabs.setCurrentIndex(2)
            page = d.samples
            self.assertIn('--resource-status', page.preview.toPlainText())
            for i, expected in enumerate(('status', 'read '+'b'*32, 'read 42', 'read '+'0123456789abcdef'*4,
                                          'write "Hello World!"', 'file', 'help')):
                page.action.setCurrentIndex(i)
                self.assertIn('--resource-'+expected, page.preview.toPlainText())
            page.action.setCurrentIndex(0)
            with patch.object(ui.QFileDialog,'getOpenFileName',return_value=(str(self.file),'')):
                page.browse.click()
            self.assertIn(str(self.file),page.preview.toPlainText())
            page.output.setCurrentIndex(1)
            self.assertIn('Start-Process',page.preview.toPlainText())
            with patch.object(ui,'QApplication') as app:
                page.copy_button.click()
                app.clipboard.return_value.setText.assert_called_once_with(page.preview.toPlainText())
            self.assertEqual(access.get(self.target), self.state)
            start.assert_not_called()
            d.close()

    def test_sample_format_selection_and_example_do_not_execute(self):
        self.setup_link()
        from nee_client import resource_settings as ui
        with patch.object(ui.LinkSettings,'refresh'), patch.object(ui.LinkJob,'start_for') as start:
            ui.show_settings(self.w)
            self.app.processEvents()
            d = self.w.link_settings
            d.findChild(ui.QTabWidget).setCurrentIndex(2)
            page = d.samples
            self.assertFalse(page.format_box.model().item(2).isEnabled())
            page.action.setCurrentIndex(1)
            self.assertTrue(page.format_box.model().item(2).isEnabled())
            page.format_box.setCurrentIndex(2)
            self.assertIn('--text',page.preview.toPlainText())
            page.example.click()
            dialog = page.findChild(ui.QDialog)
            self.assertEqual(dialog.findChild(ui.QPlainTextEdit,'sample-result').toPlainText(),'Hello World!')
            dialog.close()
            page.action.setCurrentIndex(4)
            self.assertEqual(page.format_box.currentData(),'')
            self.assertNotIn('--text',page.preview.toPlainText())
            page.format_box.setCurrentIndex(1)
            self.assertIn('--pretty',page.preview.toPlainText())
            start.assert_not_called()
            self.assertEqual(access.get(self.target),self.state)
            d.close()

    def test_menu_confirm_and_revoke(self):
        self.setup_link()
        from nee_client import resource_settings
        with patch.object(resource_settings.LinkSettings,'refresh'):
            resource_settings.show_settings(self.w)
            self.app.processEvents()
            d=self.w.link_settings
            self.assertEqual((d.limit.value(),d.budget.value(),d.write.isChecked()),(99,0,False))
            d.write.setChecked(True)
            with patch.object(d,'confirm',return_value=False):
                d.apply()
                self.assertFalse(access.get(self.target)['options']['write'])
            with patch.object(d,'confirm',return_value=True):
                d.apply()
                self.assertTrue(access.get(self.target)['options']['write'])
                d.revoke()
                self.assertFalse(access.get(self.target)['client'])
            d.close()

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Unix socket pair')
    def test_local_socket_pair_no_dialog(self):
        self.setup_link()
        self.server = ipc.QObject(self.w)
        self.server.window = self.w
        def call(op,value):
            peer, caller = ipc.QLocalSocket(self.w), ipc.QLocalSocket(self.w)
            left,right=socket.socketpair()
            with left,right:
                self.assertTrue(peer.setSocketDescriptor(left.detach()))
                self.assertTrue(caller.setSocketDescriptor(right.detach()))
            handler=ipc.Peer(self.server, peer)
            ipc.QTimer.singleShot(5000, caller, caller.abort)
            try:
                return ipc.exchange(caller,*access.credential(self.file),op,value,'7'*32)
            finally:
                caller.abort()
                self.app.processEvents()
        self.assertEqual(call('write',TEXT)['error'],'LINK_PERMISSION_DENIED')
        self.assertIsNone(getattr(self.w,'manager_window',None))
        with patch.object(self.c,'session') as factory, patch.object(model,'check_info',return_value=self.target):
            s=factory.return_value
            s.wallet=self.c.wallet
            s.api.return_value=self.target
            with patch('nee_client.resource_service.perform',return_value={'state':'STATUS'}):
                self.assertEqual(call('status','')['state'],'STATUS')
                self.wait(lambda:not self.c.busy())
            self.state['options']['write'] = True
            access.save(self.state)
            def lost(session, target, client, op, value, call_id, cancel, notify):
                notify('a'*32)
                raise ClientError('NETWORK_ERROR')
            with patch('nee_client.resource_service.perform', side_effect=lost) as send:
                reply = call('write', TEXT)
                self.wait(lambda:not self.c.busy())
                send.assert_called_once()
                self.assertEqual(reply['state'], 'UNCONFIRMED')
                self.assertEqual(reply['txid'], 'a'*32)
                self.assertEqual(reply['error'], 'NETWORK_ERROR')
        self.assertIsNone(getattr(self.w,'manager_window',None))

    @unittest.skipUnless(sys.platform == 'win32', 'Windows named pipe')
    def test_windows_pipe_without_dialog(self):
        self.setup_link()
        # NativeTests patches DPAPI to isolate the wallet. Use real Windows
        # protection for both sides of the integration credential.
        from nee_client.windows_crypto import _crypt
        with patch.object(model.windows_crypto,'protect',side_effect=lambda b:_crypt(b,False)):
            self.file = model.BASE/'windows.neelink'
            with patch.object(model.windows_crypto,'unprotect',side_effect=lambda b:b[5:]):
                self.state=access.issue(self.target,self.file)
            self.state['options']['enabled']=True
            access.save(self.state)
        real=patch.object(model.windows_crypto,'unprotect',side_effect=lambda b:_crypt(b,True))
        server=ipc.ResourceServer(self.w)
        self.assertTrue(server.isListening(),server.errorString())
        script="""
import sys
from pathlib import Path
sys.path[:0]=[str(Path.cwd()/'src'),str(Path.cwd()/'vendor')]
from nee_client import model,resource_cli
model.BASE=Path(sys.argv[1])
sys.exit(resource_cli.main(['--resource-write','test','--key-file',sys.argv[2]]))
"""
        worker=None
        real.start()
        try:
            worker=subprocess.Popen([sys.executable,'-B','-c',script,str(model.BASE),str(self.file)],
                cwd=Path(__file__).resolve().parents[1],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            self.wait(lambda:worker.poll() is not None,timeout=20)
            out,err=worker.communicate(timeout=5)
            self.assertEqual(worker.returncode,1,err[-300:])
            self.assertEqual(json.loads(out)['error'],'LINK_PERMISSION_DENIED')
            self.assertIsNone(getattr(self.w,'manager_window',None))
        finally:
            if worker is not None and worker.poll() is None:
                worker.kill()
                worker.communicate()
            real.stop()
            server.close()
