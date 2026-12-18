"""Temporary offline wallets only. No RPC, existing user files or live DPAPI."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from PySide6.QtCore import QEvent, QTimer
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMessageBox, QWidget
from nee_core.protocol import CoreError
from nee_client import model, recovery, external_reset as reset
from nee_client.account_state import wallet_module
from nee_client.controller import Controller
from nee_client.polygon_ui import PolygonWalletDialog
from nee_client.solana_ui import SolanaWalletDialog
from nee_client.recovery_ui import KeyOffer
from nee_client.language import set_language

PASSWORD = 'fixture-example-1'
NEW = 'fixture-example-2'


class RecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)
        set_language('ja', Path(__file__).resolve().parents[1])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for obj, attr, value in [(model, 'BASE', self.root/'data'),
                                 (model.windows_crypto, 'protect', lambda b: b'mock'+b),
                                 (model.windows_crypto, 'unprotect', lambda b: b[4:]),
                                 (Controller, 'poll_history', lambda c: None),
                                 (Controller, 'poll_maintenance', lambda c: None),
                                 (Controller, 'after_settings', lambda c: None),
                                 (Controller, 'begin_job', lambda *a, **kw: self.fail('network job'))]:
            p = patch.object(obj, attr, value)
            p.start()
            self.addCleanup(p.stop)
        self.w = QWidget()
        self.c = self.w.controller = Controller(self.w)
        self.backup = self.root/'copy'
        self.key = self.root/'other'/'key'
        self.key.parent.mkdir()

    def tearDown(self):
        self.w.close()
        self.w.deleteLater()
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)

    def wallet(self, chain):
        vault = wallet_module(chain)
        value = vault.generate()
        vault.save(value, PASSWORD)
        accounts = vault.public_accounts(value)
        self.c.settings['external'][chain].update(address=accounts[3], accounts=accounts,
                                                 selected_account=3, key_id=vault.fingerprint())
        model.save_settings(self.c.settings)
        return vault, value, reset.snapshot(self.c, chain)

    def test_both_chains_pair_is_independent_and_bound_to_exact_export(self):
        for chain in ('polygon','solana'):
            vault, value, before = self.wallet(chain)
            file = self.root/chain
            key = self.key.with_name(chain)
            secret = recovery.export_external(chain, value, PASSWORD, file)
            self.assertNotIn(PASSWORD.encode(), secret)
            self.assertNotEqual(vault.BACKUP + vault.encrypted(), file.read_bytes())
            self.assertEqual(value, vault.read_backup(file, PASSWORD))
            with self.assertRaises(CoreError):
                recovery.save_key(chain, file, self.root/'same', secret)
            self.assertFalse((self.root/'same').exists())
            recovery.save_key(chain, file, key, secret)
            self.assertEqual(value, recovery.load_pair(chain, file, key))
            with self.assertRaises(CoreError):
                recovery.save_key(chain, file, key, secret)
            other = file.with_suffix('.other')
            recovery.export_external(chain, value, PASSWORD, other)
            for kind, raw, k in [(chain, other.read_bytes(), secret),
                                 (chain, file.read_bytes(), secret[:-1]),
                                 (chain, file.read_bytes(), secret[:-1]+bytes([secret[-1]^1])),
                                 ('nee:test', file.read_bytes(), secret)]:
                with self.assertRaises(CoreError):
                    recovery.open_pair(kind, raw, k)
            reset.reset(self.c, chain, before, pair=(file, key))
            self.assertFalse(vault.path().exists())
            self.assertFalse(self.c.key_status()[chain])
            self.assertEqual(model.load_settings()['external'][chain]['address'], '')

    def test_missing_pair_no_fallback_pending_and_rollback(self):
        vault, value, before = self.wallet('polygon')
        sol, _, sol_before = self.wallet('solana')
        with self.assertRaises(CoreError):
            reset.reset(self.c, 'polygon', before)
        with self.assertRaises(CoreError):
            reset.reset(self.c, 'polygon', before, pair=(self.backup, self.key))
        pending = vault.path().parent/'transfers'/'one'/'pending.json'
        pending.parent.mkdir(parents=True)
        pending.write_bytes(b'pending')
        with self.assertRaises(CoreError):
            reset.reset(self.c, 'polygon', before, lost=True)
        self.assertEqual(pending.read_bytes(), b'pending')
        pending.unlink()
        with patch.object(model,'save_settings',side_effect=OSError('blocked')):
            with self.assertRaises(OSError):
                reset.reset(self.c,'polygon',before,lost=True)
        self.assertEqual(before, reset.snapshot(self.c,'polygon'))
        archive = reset.reset(self.c,'polygon',before,lost=True)
        self.assertEqual(reset.read_archive('polygon',archive,PASSWORD), value)
        with self.assertRaises(CoreError):
            reset.read_archive('polygon',archive,NEW)
        self.assertEqual(sol_before, reset.snapshot(self.c,'solana'))
        self.assertTrue(sol.path().exists())

    def test_rekey_all_addresses_selection_and_old_backup(self):
        for chain in ('polygon','solana'):
            vault, value, before = self.wallet(chain)
            old = self.root/chain
            vault.export_backup(old,PASSWORD)
            with self.assertRaises(CoreError):
                reset.rekey(self.c,chain,before,vault.generate(),NEW)
            self.assertEqual(before,reset.snapshot(self.c,chain))
            with patch.object(model,'save_settings',side_effect=OSError('blocked')):
                with self.assertRaises(OSError):
                    reset.rekey(self.c,chain,before,value,NEW)
            self.assertEqual(before,reset.snapshot(self.c,chain))
            reset.rekey(self.c,chain,before,value,NEW)
            self.assertEqual(vault.unlock(NEW),value)
            with self.assertRaises(CoreError):
                vault.unlock(PASSWORD)
            self.assertEqual(vault.read_backup(old,PASSWORD),value)
            profile = model.load_settings()['external'][chain]
            self.assertEqual(profile['selected_account'],3)
            self.assertEqual(profile['accounts'],before[0]['accounts'])
            self.assertTrue(self.c.key_status()[chain])
            with self.assertRaises(CoreError):
                reset.reset(self.c,chain,before,lost=True)

    def test_drawer_pair_via_controller_and_wrong_network(self):
        wallet = self.c.wallet = model.Wallet.create('production')
        filename = self.backup.with_suffix('.nlck')
        replies = []
        offer = KeyOffer()
        def receive(raw):
            replies.append(json.loads(raw)['kind'])
            if replies[-1]=='backup_saved':
                offer.start(*self.c.key_offer)
        self.c.reply.connect(receive)
        with patch.object(QFileDialog,'getSaveFileName',return_value=(str(filename),'')):
            self.c.invoke('backup',json.dumps({'password':PASSWORD}))
        self.assertIn('backup_saved',replies)
        self.assertIsNone(self.c.key_offer)
        with patch.object(QFileDialog,'getSaveFileName',return_value=(str(self.key),'')):
            offer.choose()
        self.assertIsNone(offer.secret)
        key = self.key.with_suffix('.nlckey')
        self.assertEqual(model.backup_decrypt(filename.read_bytes(),PASSWORD,'production').account,wallet.account)
        with self.assertRaises(CoreError):
            recovery.load_pair('nee:test',filename,key)
        self.c.selected_backup = filename
        with patch.object(QFileDialog,'getOpenFileName',return_value=(str(key),'')):
            self.c.invoke('restore_file','{"use_key":true}')
        self.assertEqual(self.c.pending['wallet'].account,wallet.account)
        self.assertTrue(self.c.pending['via_key'])
        offer.close()

    def test_two_confirmations_cancel_then_retire_and_reopen(self):
        for chain, klass, token in [('polygon',PolygonWalletDialog,'RESET POL'),('solana',SolanaWalletDialog,'RESET SOL')]:
            vault,value,before = self.wallet(chain)
            dlg = klass(self.w)
            dlg.show()
            def choose_missing():
                box = self.app.activeModalWidget()
                next(b for b in box.buttons() if box.buttonRole(b)==QMessageBox.DestructiveRole).click()
            for typed, ok in [('wrong',True),(token,False),(token,True)]:
                QTimer.singleShot(0,choose_missing)
                with patch.object(QInputDialog,'getText',return_value=(typed,ok)) as prompt:
                    dlg.reset_button.click()
                prompt.assert_called_once()
                if not ok or typed!=token:
                    self.assertEqual(before,reset.snapshot(self.c,chain))
            self.assertEqual(dlg.stage,'entry')
            self.assertFalse(dlg.choices['archive'].isHidden())
            path=next(reset.archives(chain).glob('*.dpapi'))
            dlg.start('archive')
            dlg.password.setText(NEW)
            dlg.confirm.setText(NEW)
            dlg.password_next()
            dlg.old_password.setText(PASSWORD)
            with patch.object(QFileDialog,'getOpenFileName',return_value=(str(path),'')):
                dlg.restore_backup()
            self.assertEqual(dlg.pending,value)
            dlg.close()

    def test_rekey_from_seed_save_pair_and_use_it_in_dialog(self):
        vault,value,before=self.wallet('polygon')
        dlg=PolygonWalletDialog(self.w)
        dlg.forgot.click()
        dlg.choices['seed'].click()
        dlg.password.setText(NEW)
        dlg.confirm.setText(NEW)
        dlg.password_next()
        dlg.input.setPlainText(value['mnemonic'])
        dlg.import_input()
        dlg.checked.setChecked(True)
        for field,idx in zip(dlg.answers,dlg.indices):
            field.setText(value['mnemonic'].split()[idx])
        with patch.object(QFileDialog,'getSaveFileName',return_value=(str(self.backup),'')):
            dlg.save()
        self.assertEqual(dlg.stage,'done',dlg.message.text())
        self.assertEqual(vault.unlock(NEW),value)
        with patch.object(QFileDialog,'getSaveFileName',return_value=(str(self.key),'')):
            dlg.offer.save.click()
        self.assertIsNone(dlg.offer.secret)
        dlg.close()
        dlg=PolygonWalletDialog(self.w)
        dlg.forgot.click()
        dlg.choices['pair'].click()
        dlg.password.setText(PASSWORD)
        dlg.confirm.setText(PASSWORD)
        dlg.password_next()
        files=[(str(self.backup)+'.polwallet',''),(str(self.key)+'.polkey','')]
        with patch.object(QFileDialog,'getOpenFileName',side_effect=files):
            dlg.choose_file.click()
        self.assertEqual(value,dlg.pending)
        dlg.timeout_lock()
        self.assertIsNone(dlg.pending)
        self.assertEqual(dlg.stage,'manage')
        dlg.close()

    def test_standard_reset_rechecks_pair_after_final_prompt(self):
        vault,value,before=self.wallet('polygon')
        secret=recovery.export_external('polygon',value,PASSWORD,self.backup)
        recovery.save_key('polygon',self.backup,self.key,secret)
        dlg=PolygonWalletDialog(self.w)
        dlg.show()
        def choose_normal():
            box=self.app.activeModalWidget()
            next(b for b in box.buttons() if box.buttonRole(b)==QMessageBox.ActionRole).click()
        def swap_files(*_):
            self.key.write_bytes(secret[:-1])
            return 'RESET POL',True
        for action in (swap_files,lambda *_: ('RESET POL',True)):
            self.key.write_bytes(secret)
            QTimer.singleShot(0,choose_normal)
            files=[(str(self.backup),''),(str(self.key),'')]
            with patch.object(QFileDialog,'getOpenFileName',side_effect=files), \
                 patch.object(QInputDialog,'getText',side_effect=action) as prompt:
                dlg.reset_button.click()
            prompt.assert_called_once()
            if action is swap_files:
                self.assertEqual(before,reset.snapshot(self.c,'polygon'))
                self.assertEqual(dlg.stage,'manage')
        self.assertFalse(vault.path().exists())
        self.assertEqual(dlg.stage,'entry')
        dlg.close()

    def test_individual_key_cannot_replace_seed_wallet_and_key_expires(self):
        vault,value,before=self.wallet('polygon')
        with self.assertRaises(CoreError):
            reset.rekey(self.c,'polygon',before,vault.from_private(value['private']),NEW)
        self.assertEqual(reset.snapshot(self.c,'polygon'),before)
        dialog=PolygonWalletDialog(self.w)
        dialog.unlock_password.setText(PASSWORD)
        with patch.object(QFileDialog,'getSaveFileName',return_value=(str(self.backup),'')):
            dialog.backup()
        self.assertTrue(dialog.offer.secret)
        dialog.offer.expire()
        self.assertIsNone(dialog.offer.secret)
        self.assertTrue(dialog.offer.save.isHidden())
        dialog.close()

    def test_same_folder_warning_and_retry_for_all_wallets(self):
        for kind, suffix in [('solana','.solkey'), ('polygon','.polkey'), ('nee:test','.nlckey')]:
            chain=kind.split(':')[0]
            backup=self.root/(chain+'.backup')
            if chain=='nee':
                secret=recovery.export_drawer(model.Wallet.create('test'),PASSWORD,'test',backup)
            else:
                secret=recovery.export_external(chain,wallet_module(chain).generate(),PASSWORD,backup)
            offer=KeyOffer()
            offer.start(kind,backup,secret)
            warnings=[]
            def retry():
                box=self.app.activeModalWidget()
                warnings.append((box.icon(),box.text(),box.informativeText(),box.defaultButton().text()))
                box.defaultButton().click()
            QTimer.singleShot(0,retry)
            target=self.key.with_suffix(suffix)
            paths=[(str(self.root/target.name),''),(str(self.key),'')]
            with patch.object(QFileDialog,'getSaveFileName',side_effect=paths) as choose:
                offer.save.click()
            self.assertEqual(len(warnings),1)
            icon, title, description, action=warnings[0]
            self.assertEqual(icon,QMessageBox.Warning)
            self.assertIn('同じフォルダー',title)
            self.assertIn('別のフォルダー',description)
            self.assertEqual(action,'保存先を選び直す')
            self.assertEqual(choose.call_count,2)
            self.assertFalse((self.root/target.name).exists())
            self.assertEqual(target.read_bytes(),secret)
            self.assertIsNone(offer.secret)
            offer.close()

    def test_cancel_warning_leaves_original_backup_and_allows_later_retry(self):
        value=wallet_module('solana').generate()
        secret=recovery.export_external('solana',value,PASSWORD,self.backup)
        original=self.backup.read_bytes()
        offer=KeyOffer()
        offer.start('solana',self.backup,secret)
        QTimer.singleShot(0,lambda:self.app.activeModalWidget().button(QMessageBox.Cancel).click())
        with patch.object(QFileDialog,'getSaveFileName',return_value=(str(self.root/'bad.solkey'),'')) as choose:
            offer.save.click()
        choose.assert_called_once()
        self.assertFalse((self.root/'bad.solkey').exists())
        self.assertEqual(self.backup.read_bytes(),original)
        self.assertTrue(offer.timer.isActive())
        self.assertEqual(offer.secret,secret)
        with patch.object(QFileDialog,'getSaveFileName',return_value=(str(self.key),'')):
            offer.save.click()
        self.assertEqual(recovery.load_pair('solana',self.backup,self.key.with_suffix('.solkey')),value)
        offer.close()
