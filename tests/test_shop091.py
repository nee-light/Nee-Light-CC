"""Fully local SDK fixture. No keys from real wallets, RPC or network."""
import json
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import httpx
import test_v067_sender as base
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from nee_core.protocol import digest,public_hex,account_id,CoreError
from nee_core.shop_rules import ASSETS,MAIN,verify_source
from nee_client import shop


class PurchaseTests(unittest.TestCase):
    def setUp(self):
        self.old=base.Sender067Tests()
        self.old.setUp()
        self.addCleanup(self.old.tearDown)
        self.old.sol_to=ASSETS['NEET']['recipient']
        self.cancel=threading.Event()
        key=Ed25519PrivateKey.generate()
        self.wallet=SimpleNamespace(public_key=public_hex(key),key=key,account=account_id(public_hex(key)))
        self.session=SimpleNamespace(environment='production',info={'chain_id':MAIN},api=self.api,
            wallet=self.wallet,journal=lambda:None,command_journal=lambda:None)
        self.state=dict(chain_id=MAIN,account=self.wallet.account,decimals=2,now=100,remaining='5000000',
            stock='2000000',order=None,last=None,assets={a:dict(spec,revision=2,accepting=True,
            places=18 if a=='NTT' else 6,height=92,rpc='OK') for a,spec in ASSETS.items()})
        self.deny=False
        self.setup_chain('polygon')

    def setup_chain(self,chain):
        self.sender=self.old.sender(chain)
        self.params=dict(chain=chain,profile=self.sender.profile,actor=self.wallet.account,
                         n=20 if chain=='polygon' else 5)
        def reply(req):
            m=json.loads(req.content)['method']
            if m in ('eth_sendRawTransaction','sendTransaction'):
                self.assertTrue(self.state['order'])
            resp=self.old.reply(req)
            if m=='getTokenAccountsByOwner':
                value=resp.json()
                value['result']['value'][0]['account']['data']['parsed']['info']['tokenAmount']['amount']='100000000'
                return httpx.Response(200,json=value)
            return resp
        self.sender=shop.Sender(chain,self.sender.profile,httpx.MockTransport(reply))
        self.old.current=self.sender
        self.old.readers.append(self.sender)

    def api(self,method,path,data=None,**kw):
        if path.startswith('/api/v1/client/shop?order_id='):
            oid=path.split('=',1)[1]
            candidates=(getattr(self,'selected',None),self.state['order'],self.state['last'])
            return dict(self.state,selected=next((o for o in candidates if o and o['order_id']==oid),None))
        if path=='/api/v1/client/shop':
            return dict(self.state)
        if '/accounts/' in path:
            return dict(public_key=self.wallet.public_key,nonce=1+int(bool(self.state['last'])))
        self.assertEqual((method,path),('POST','/api/v1/commands'))
        if self.deny:
            raise CoreError('EXCHANGE_STOCK_INSUFFICIENT')
        d=data['body']['data']
        verify_source(self.wallet.account,d)
        self.assertEqual(d['amount'],'16000')
        self.assertNotIn('private',json.dumps(data))
        self.state['order']=dict(d,rule=ASSETS[d['asset']],expires_at=3700,
            account=self.wallet.account,height=99+data['body']['nonce'],status='RESERVED')
        return dict(request_id=d['order_id'],actor=self.wallet.account,command_hash=digest(data),status='COMMITTED')

    def run_op(self,op,**extra):
        with patch('nee_client.shop.Sender',return_value=self.sender),patch.object(self.sender,'close'):
            return shop.execute(self.session,op,dict(self.params,**extra),self.cancel)

    def test_signed_both_networks_no_repeat_after_http_failure(self):
        for chain in ['polygon','solana']:
            if chain=='solana':self.setup_chain(chain)
            self.old.send_fail=True
            review=self.run_op('shop_quote')
            result=self.run_op('shop_buy',review=review,password='sign-password')
            self.assertTrue(result['broadcast_uncertain'])
            self.assertEqual(self.sender.journal()['shop_order'],result['order']['order_id'])
            self.assertEqual(self.run_op('shop_status')['order'],result['order'])
            with self.assertRaises(CoreError):
                self.run_op('shop_buy',review=review,password='sign-password')
            self.state.update(last=dict(result['order'],status='CREDITED'),order=None)
            self.run_op('shop_status')
            self.assertIsNone(self.sender.journal())
        self.assertEqual([m for m,p in self.old.calls if m in ('eth_sendRawTransaction','sendTransaction')],
                         ['eth_sendRawTransaction','sendTransaction'])

    def test_journal_reconciles_after_purchase_on_other_network(self):
        review=self.run_op('shop_quote')
        o=self.run_op('shop_buy',review=review,password='sign-password')['order']
        self.selected=dict(o,status='CREDITED')
        self.state.update(last=dict(order_id='other',asset='NEET'),order=None)
        self.run_op('shop_status')
        self.assertIsNone(self.sender.journal())

    def test_no_send_if_reservation_rejected_or_quote_changed(self):
        review=self.run_op('shop_quote')
        self.deny=True
        with self.assertRaisesRegex(CoreError,'EXCHANGE_STOCK_INSUFFICIENT'):
            self.run_op('shop_buy',review=review,password='sign-password')
        self.state['assets']['NTT']['rate']=9
        with self.assertRaisesRegex(CoreError,'TRANSFER_REVIEW_CHANGED'):
            self.run_op('shop_buy',review=review,password='sign-password')
        self.assertIsNone(self.sender.journal())
        self.assertNotIn('eth_sendRawTransaction',[m for m,p in self.old.calls])

    def refresh_after_restart(self):
        from nee_client.controller import Job
        # Reconstruct from disk, with no live dialog, previous worker or retained sender.
        session=SimpleNamespace(**vars(self.session))
        session.refresh=lambda cancel:dict(account={'public_key':self.wallet.public_key})
        events=[]
        job=Job('refresh','production',session=session,params={'_background':True})
        job.event.connect(lambda kind,event:events.append((kind,event)))
        with patch.object(shop.Sender,'broadcast') as send, patch.object(shop.Sender,'rpc') as rpc:
            job.perform()
            send.assert_not_called()
            rpc.assert_not_called()
        self.assertEqual([k for k,event in events],['result'],events)

    def test_auto_check_after_close_and_restart_both_chains_and_legacy(self):
        from time import monotonic
        from nee_client.controller import Controller
        from nee_client.game_window import GameWindow,purchase_wait_text
        c=SimpleNamespace(wallet=self.wallet,settings={'networks':{'production':dict(
            chain_id=MAIN,core_public_key='fixture',genesis_hash='fixture')}},environment='production',
            has_pending_transfer=lambda:False,pending=None,foreground_busy=lambda:False,maintenance_state=lambda:{})
        c.has_pending_activity=lambda:Controller.has_pending_activity(c)
        g=SimpleNamespace(owner=SimpleNamespace(controller=c),app_id='1',values={'required_features':['nee-slots-v1']},
            starting=False,registry_ok=True,availability={'start_allowed':True},entry_at=monotonic(),recoverable=False)
        self.assertTrue(GameWindow.allowed(g))
        for chain in ('polygon','solana'):
            if chain=='solana':self.setup_chain(chain)
            order=self.run_op('shop_buy',review=self.run_op('shop_quote'),password='sign-password')['order']
            if chain=='polygon':
                pending=self.sender.journal()
                pending.pop('shop_account')
                shop.write_json(self.sender.path,pending)
            self.refresh_after_restart()
            self.assertFalse(GameWindow.allowed(g))
            self.assertIn(chain.title(),purchase_wait_text(c))
            with patch.object(self.sender,'broadcast') as send,patch.object(self.sender,'rpc') as rpc:
                self.assertEqual(self.sender.resume()['state'],'SHOP_PENDING')
                rpc.assert_not_called()
                send.assert_not_called()
            self.state.update(last=dict(order,status='CREDITED'),order=None)
            self.refresh_after_restart()
            self.assertIsNone(self.sender.journal())
            self.assertTrue(GameWindow.allowed(g))
            self.assertFalse(purchase_wait_text(c))
            self.assertEqual(self.sender.status()['state'],'COMMITTED')
            self.assertEqual(shop.marker(self.wallet.account,order['asset'])[0],order['order_id'])
            if chain=='polygon':self.selected=self.state['last']
        self.setup_chain('polygon')
        self.assertEqual(self.run_op('shop_status')['last'],self.selected)
        self.assertEqual(shop.marker('another-account','NTT'),('',-1))
        self.assertEqual([m for m,p in self.old.calls if m in ('eth_sendRawTransaction','sendTransaction')],
                         ['eth_sendRawTransaction','sendTransaction'])

    def test_mismatched_or_unavailable_order_keeps_pending_until_exact_cancellation(self):
        order=self.run_op('shop_buy',review=self.run_op('shop_quote'),password='sign-password')['order']
        before=self.sender.path.read_bytes()
        self.state.update(last=None,order=None)
        self.assertTrue(self.run_op('shop_status')['unresolved'])
        with patch.object(self.session,'api',side_effect=CoreError('NETWORK_ERROR')):
            self.refresh_after_restart()
        self.assertEqual(self.sender.path.read_bytes(),before)
        for field in ('txid','source_address','source_amount','account','order_id','asset'):
            self.state['last']=dict(order,status='CREDITED',**{field:'incorrect'})
            self.refresh_after_restart()
            self.assertEqual(self.sender.path.read_bytes(),before,field)
        self.state.update(last=dict(order,status='CANCELLED'))
        stopped=threading.Event()
        stopped.set()
        shop.reconcile(self.session,stopped)
        self.assertEqual(self.sender.path.read_bytes(),before)
        self.refresh_after_restart()
        self.assertIsNone(self.sender.journal())
        self.assertEqual(self.sender.status()['state'],'SHOP_CLOSED')

    def test_unspecified_network_history_other_drawer_and_normal_send_are_not_settled(self):
        order=self.run_op('shop_buy',review=self.run_op('shop_quote'),password='sign-password')['order']
        self.state.update(last=dict(order,status='CREDITED'),order=None)
        pending=self.sender.journal()
        for actor in ('another',None):
            if actor:
                pending['shop_account']=actor
            else:
                pending.pop('shop_account')
                pending.pop('shop_order')
            shop.write_json(self.sender.path,pending)
            with patch.object(self.session,'api') as api:
                self.refresh_after_restart()
                api.assert_not_called()
            self.assertEqual(self.sender.journal(),pending)
        self.setup_chain('solana')
        self.assertIsNone(self.run_op('shop_status')['last'])

class ShopUITests(unittest.TestCase):
    def test_stock_daily_limit_and_pending_message(self):
        from PySide6.QtWidgets import QApplication,QWidget
        from PySide6.QtCore import Signal,QEvent
        from nee_client.shop_ui import ShopDialog,LIMIT,STOCK,DELAY
        from nee_client.language import set_language
        class Window(QWidget):
            reply=Signal(str)
        app=QApplication.instance() or QApplication([])
        app.setQuitOnLastWindowClosed(False)
        w=Window()
        w.controller=SimpleNamespace(reply=w.reply,wallet=SimpleNamespace(account='2xDemo'),
            settings={'external':{'polygon':{'address':'0x'+'a'*40}}})
        set_language('ja',base.ROOT)
        dlg=ShopDialog(w,'polygon')
        dlg.timer.stop()
        dlg.show()
        data=dict(order=None,last=None,assets={'NTT':dict(rate=8,choices=ASSETS['NTT']['choices'],
            enabled=True,accepting=True,rpc='OK')},stock='16000',remaining='5000000',decimals=2)
        dlg.display(data)
        app.processEvents()
        self.assertEqual([b.isEnabled() for b in dlg.buttons],[True]+[False]*5)
        dlg.display(dict(data,stock='0'))
        self.assertEqual(dlg.message.text(),STOCK)
        data['assets']['NTT'].update(accepting=False,rpc='LIMIT')
        dlg.display(data)
        self.assertEqual(dlg.message.text(),LIMIT)
        self.assertTrue(dlg.grid.isHidden())
        dlg.display(dict(data,order=dict(order_id='one',phase='WAITING',txid='0x123',
            asset='NTT',source_amount='20',amount='16000')))
        self.assertEqual(dlg.message.text(),DELAY)
        self.assertFalse(dlg.copy.isHidden())
        dlg.close()
        app.sendPostedEvents(None,QEvent.DeferredDelete)
        w.close()
        w.deleteLater()
        app.sendPostedEvents(None,QEvent.DeferredDelete)
        app.processEvents()


class ShopWaitTests(unittest.TestCase):
    def setUp(self):
        from PySide6.QtWidgets import QApplication,QWidget
        from PySide6.QtCore import Signal
        from nee_client.language import set_language
        class Owner(QWidget):
            reply=Signal(str)
        self.app=QApplication.instance() or QApplication([])
        self.app.setQuitOnLastWindowClosed(False)
        set_language('ja',base.ROOT)
        self.owner=Owner()
        self.jobs=[]
        self.busy=True
        self.ctrl=self.owner.controller=SimpleNamespace(
            environment='production',reply=self.owner.reply,wallet=SimpleNamespace(account='demo'),
            settings={'external':{'polygon':{'address':'one','rpc':'test1'},'solana':{'address':'two','rpc':'test2'}}},
            busy=lambda:self.busy,retry=None,snapshot=lambda:{'settings':self.ctrl.settings},
            begin_job=lambda op,params:self.jobs.append((op,params)))
        self.view=dict(order=None,last=None,assets={a:dict(spec,accepting=True,enabled=True,rpc='OK')
                       for a,spec in ASSETS.items()},stock='10000000',remaining='5000000',decimals=2)

    def dialog(self,chain='polygon'):
        from nee_client.shop_ui import ShopDialog
        d=ShopDialog(self.owner,chain)
        d.show()
        d.display(self.view)
        return d

    def tearDown(self):
        from PySide6.QtCore import QEvent
        self.owner.close()
        self.owner.deleteLater()
        self.app.sendPostedEvents(None,QEvent.DeferredDelete)

    def test_selection_waits_then_quotes_once_without_signing(self):
        from PySide6.QtCore import QEventLoop,QTimer
        for chain in ('polygon','solana'):
            self.busy=True
            self.jobs.clear()
            d=self.dialog(chain)
            d.buttons[1].click()
            d.buttons[0].click()
            d.reload()
            self.assertTrue(d.grid.isHidden())
            self.assertFalse(d.refresh.isEnabled())
            self.assertIn(str(d.choices[1]),d.message.text())
            self.assertTrue(d.idle_timer.isActive())
            self.assertEqual(self.jobs,[])
            self.busy=False
            loop=QEventLoop()
            d.idle_timer.timeout.connect(loop.quit)
            QTimer.singleShot(1500,loop.quit)
            loop.exec()
            d.resume_read()
            self.assertEqual(len(self.jobs),1)
            op,args=self.jobs[0]
            self.assertEqual((op,args['n']),('shop_quote',d.choices[1]))
            self.assertNotIn('password',args)
            self.assertFalse(d.idle_timer.isActive())
            review=dict(n=args['n'],rate=8,external=dict(fee='1000',rent='0',fee_asset='POL',
                                                        address='one',to='destination'))
            self.ctrl.reply.emit(json.dumps(dict(kind=op,context=dict(flow_id=d.flow),value=review)))
            self.assertTrue(d.password.isVisible())
            self.assertFalse(d.pay.isEnabled())
            d.close()

    def test_timeout_then_manual_status(self):
        d=self.dialog()
        with patch('nee_client.shop_ui.monotonic',return_value=10):
            d.buttons[0].click()
        with patch('nee_client.shop_ui.monotonic',return_value=30):
            d.resume_read()
        self.assertFalse(d.waiting)
        self.assertIsNone(d.pending_read)
        self.assertIn('状態を確認',d.message.text())
        self.assertTrue(d.refresh.isEnabled())
        self.busy=False
        d.refresh.click()
        self.assertEqual([x[0] for x in self.jobs],['shop_status'])
        d.close()

    def test_retry_close_and_account_change_cancel_selection(self):
        self.busy=False
        self.ctrl.retry={'at':42}
        d=self.dialog()
        d.buttons[0].click()
        d.resume_read()
        d.close()
        self.assertIsNone(d.pending_read)
        self.assertFalse(d.idle_timer.isActive())
        d.resume_read()
        d=self.dialog()
        d.buttons[0].click()
        self.ctrl.settings['external']['polygon']['address']='changed'
        self.ctrl.retry=None
        d.resume_read()
        self.assertFalse(d.active)
        self.assertEqual(self.jobs,[])

    def test_busy_purchase_is_never_queued_or_replayed(self):
        d=self.dialog()
        d.review={'n':20}
        d.password.setText('fixture-only')
        d.buy()
        self.assertFalse(d.password.text())
        self.assertIn('購入は開始していません',d.message.text())
        self.assertIsNone(d.pending_read)
        self.assertFalse(d.idle_timer.isActive())
        self.busy=False
        d.resume_read()
        self.assertEqual(self.jobs,[])
        d.close()

    def test_close_hint_is_only_shown_for_active_payment_progress(self):
        d=self.dialog()
        self.assertTrue(d.close_hint.isHidden())
        for phase in ('WAITING','CONFIRMING','PAID','EXCEPTION','FAILED','EXPIRED'):
            order=dict(order_id='one',phase=phase,txid='0x123',asset='NTT',source_amount='20',amount='16000')
            d.display(dict(self.view,order=order))
            self.assertEqual(d.close_hint.isVisible(),phase in ('WAITING','CONFIRMING','PAID'))
            self.assertIn('閉じても',d.close_hint.text())
        d.display(self.view)
        self.assertTrue(d.close_hint.isHidden())
        d.close()

    def test_hide_foreign_order_and_copy_even_when_intake_stopped(self):
        self.ctrl.request=lambda *args:None
        for chain,asset,other in [('polygon','NTT','NEET'),('solana','NEET','NTT')]:
            d=self.dialog(chain)
            self.view['assets'][asset].update(accepting=False,enabled=False)
            own=dict(order_id='one',asset=asset,txid='tx-one',phase='CREDITED',status='CREDITED',
                     source_amount='20' if asset=='NTT' else '5',amount='16000')
            d.display(dict(self.view,last=own))
            self.assertIn('交付完了',d.detail.toPlainText())
            self.assertTrue(d.copy.isVisible())
            foreign=dict(own,asset=other,txid='tx-two')
            d.display(dict(self.view,last=foreign))
            self.assertTrue(d.detail.isHidden() and d.copy.isHidden())
            self.assertFalse(d.detail.toPlainText() or d.txid)
            self.assertIn('停止',d.message.text())
            self.view['assets'][asset].update(accepting=True,enabled=True)
            d.display(dict(self.view,last=foreign))
            self.assertTrue(d.grid.isVisible())
            self.assertNotIn('前回',d.message.text())
            d.display(dict(self.view,order=dict(foreign,status='RESERVED',phase='WAITING')))
            self.assertIn(other,d.message.text())
            self.assertTrue(d.grid.isHidden() and d.copy.isHidden() and d.detail.isHidden())
            self.assertTrue(d.timer.isActive())
            d.display(dict(self.view,unresolved=True))
            self.assertTrue(d.grid.isHidden() and d.timer.isActive())
            d.close()
