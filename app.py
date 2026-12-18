import os
import sys
import tempfile
import traceback
from contextlib import redirect_stderr
from pathlib import Path
ROOT=Path(getattr(sys,'_MEIPASS',Path(__file__).resolve().parent))
sys.path[:0]=[str(ROOT/'src'),str(ROOT/'vendor')]

def isolate_probe():
    report=os.environ.get('NEE_CLIENT_RESTART_PROBE')
    if report:
        from nee_client import model,updater
        model.BASE=updater.BASE=Path(report).resolve().parent/'runtime'

def main():
    if '--optional-game-host' in sys.argv:
        from nee_client.resources import overlay as game_overlay
        game_overlay(ROOT)
        from nee_client.game_child import main as game_main
        return game_main(ROOT,sys.argv[sys.argv.index('--optional-game-host')+1:])
    isolate_probe()
    from nee_client.resources import overlay
    overlay(ROOT)
    if '--update-restart-probe' in sys.argv:
        import json
        from nee_client import updater
        directory=Path(sys.argv[sys.argv.index('--update-restart-probe')+1]).resolve();directory.mkdir(parents=True,exist_ok=True)
        try:
            updater.BASE=directory/'runtime';updater.make_zip(sys.executable,directory/'probe.zip')
            script=updater.prepare_update(directory/'probe.zip')
            (directory/'old-root.txt').write_text(str(ROOT),encoding='utf-8')
            (directory/'probe-helper.json').write_text(json.dumps({'script':str(script),'log':str(script.parent/'helper-output.log')}),encoding='utf-8')
            os.environ['NEE_CLIENT_RESTART_PROBE']=str(directory/'restarted.json');updater.launch_update(script);return 0
        except Exception as error:
            (directory/'probe-error.json').write_text(json.dumps({'code':getattr(error,'code',type(error).__name__)}),encoding='utf-8');return 1
    from PySide6.QtCore import QTimer
    if '--self-check' in sys.argv:
        if sys.platform=='win32':
            from nee_client.windows_crypto import protect,unprotect
            assert unprotect(protect(b'Nee-Client-check'))==b'Nee-Client-check'
        from PySide6.QtWidgets import QApplication
        from nee_client.gui import Window
        from nee_client import model,updater
        # Never inspect a real user's wallet or settings in a build/update probe.
        with tempfile.TemporaryDirectory(prefix='nee-client-self-check-') as isolated:
            model.BASE=updater.BASE=Path(isolated)
            wallet=model.Wallet('test',bytes(32),True)
            assert len(wallet.seed().split())==24 and wallet.account.startswith('2x1q')
            assert model.wallet_from_seed('test',wallet.seed()).account==wallet.account
            from nee_client import solana_wallet
            sol=solana_wallet.from_seed('abandon '*11+'about')
            assert sol['address']=='HAgk14JpMQLgt6rVgv7cBQFJWFto5Dqxi472uT3DKpqk'
            assert len(solana_wallet.public_accounts(sol))==5
            assert solana_wallet.from_seed(' '.join(f'{i+1:02d}. {w}' for i,w in enumerate(sol['mnemonic'].split())))==sol
            if sys.platform=='win32':
                solana_wallet.save(sol,'isolated-self-check')
                assert solana_wallet.unlock('isolated-self-check')==sol
            from eth_account import Account
            from solders.keypair import Keypair
            from spl.token.models import TransferCheckedParams
            from nee_client.external_sender import amount_units
            assert amount_units('0.100000000000000001',18)==100000000000000001
            assert len(bytes(Keypair.from_seed(bytes(32))))==64
            assert Account.from_key(bytes([1])*32).address.startswith('0x')
            from nee_client import polygon_wallet
            pol=polygon_wallet.from_seed('abandon '*11+'about')
            assert pol['address']=='0x9858EfFD232B4033E47d90003D41EC34EcaEda94'
            assert len(polygon_wallet.public_accounts(pol))==5
            assert polygon_wallet.from_private(pol['private'])['address']==pol['address']
            if sys.platform=='win32':
                polygon_wallet.save(pol,'isolated-polygon-check')
                assert polygon_wallet.unlock('isolated-polygon-check')==pol
            from nee_client.history import KINDS,HistoryIcon
            app=QApplication([])
            for art in {v[1] for v in KINDS.values()}|{'10_record','game-1','game-default'}:
                icon=HistoryIcon(ROOT,art);assert not icon.pixmap.isNull(),art
            from PySide6.QtGui import QPixmap
            for currency in ('ntt','neet','pol','sol'):assert not QPixmap(str(ROOT/'assets/history/external'/(currency+'.png'))).isNull(),currency
            from nee_client.shared_assets import validate_assets,NEEKO_FILES,neeko_path,SE_FILES,se_path,SLOT_EXPRESSIONS
            assert validate_assets(ROOT)=={'neeko':len(NEEKO_FILES),'se':len(SE_FILES)}
            from nee_client.game_common import validate as validate_game_common
            assert validate_game_common(ROOT)=={'se':11,'pixel_neeko':1}
            for ident in NEEKO_FILES:assert not QPixmap(str(neeko_path(ROOT,ident))).isNull(),ident
            from nee_client.startup import COPY
            assert len(COPY)==6
            from nee_client.slot_sound import SR
            import json,zlib
            bank=json.loads(zlib.decompress((ROOT/'assets/sound/sound_bank.json.z').read_bytes()))
            assert SR==16000 and bank['normal']['bpm']==136 and bank['normal']==bank['bonus']
            assert len(bank['se'])==10
            assert all(se_path(ROOT,ident).is_file() for ident in SE_FILES)
            assert not QPixmap(str(ROOT/'assets/art/games/slots-cabinet-077.png')).isNull()
            from nee_client.shared_assets import GAME_HISTORY_IMAGES, history_art_path
            for art in GAME_HISTORY_IMAGES.values():
                assert not QPixmap(str(history_art_path(ROOT,art))).isNull(),art
            for ident in SLOT_EXPRESSIONS.values():assert not QPixmap(str(neeko_path(ROOT,ident))).isNull()
            from nee_client.slot_ui import SlotPage
            from nee_client.slot_worker import SlotWorker
            from nee_client.slot_contract import presentation
            import json
            module=json.loads((ROOT/'assets/games/nee_slots/module.json').read_text(encoding='utf-8'))
            assert presentation(module)['version']=='1.0.0' and all(len(r)==32 for r in module['rules']['reels'])
            assert all(r.count(s)==4 for r in module['rules']['reels'] for s in ('pig','chicken','rabbit'))
            from nee_client.slot_art import SlotArt
            artwork=SlotArt(ROOT);assert set(artwork.sprites)=={'seven','niiko','pig','chicken','rabbit'} and all(not p.isNull() for p in artwork.sprites.values())
            from nee_core.slots import ENGINE
            assert ENGINE=='nee-slots-v1'
            from nee_core.nlsc_rules import ENGINE as NLSC_ENGINE,REELS
            assert NLSC_ENGINE=='nee-slots-v2' and all('blank' not in reel for reel in REELS)
            for banner in ('slots-card.png','slots-header.png','slots-history.png','kuma-card.png','kuma-header.png'):assert not QPixmap(str(ROOT/'assets/art/games'/banner)).isNull(),banner
            from nee_client.game_packages import PreviewPackages,BLANK_RUNTIME,BLANK_MODULE_HASH,ui_document
            assert PreviewPackages(ROOT,base=Path(isolated)/'app',environment='test').keys()
            ui_document({'runtime':BLANK_RUNTIME,'app_id':'2','version':'0.1.0','module_hash':BLANK_MODULE_HASH,'title':'くまトス！','palette':{'surface':'#ffffff','bar':'#eff5e3','footer':'#29472d','ink':'#ffffff'}})
            assert b'Free Software Foundation' in (ROOT/'assets/licensing/LICENSE.md').read_bytes()
            assert 'NEETCOIN Project' in (ROOT/'assets/licensing/LICENSING.md').read_text('utf-8')
            from nee_client.external_ui import SepiaArt
            assert not SepiaArt(ROOT/'assets/art/sepia-source.png').pixmap.isNull()
            window=Window(ROOT);outcome=[1];checked=[False]
            # This isolated build probe must not start a real public reader.
            window.controller.maintenance_timer.stop()
            def closed():
                outcome[0]=0 if checked[0] else 1
                app.quit()
            window.destroyed.connect(closed)
            def inspect():
                from nee_client.solana_ui import SolanaWalletDialog
                probe=SolanaWalletDialog(window);assert probe.objectName()=='solana-wallet-dialog';probe.close()
                from nee_client.polygon_ui import PolygonWalletDialog
                probe=PolygonWalletDialog(window);assert probe.objectName()=='polygon-wallet-dialog';probe.close()
                from nee_client.game_window import GameWindow
                game=GameWindow(window,None);assert not game.launch.isEnabled() and game.worker is None;game.close()
                from nee_client.blank_runtime import BlankWindow
                from nee_client.game_catalogue import KUMA,SANMA,WINDOG21,GURUGURU_QUIZ,VISIBLE_IDS,banner
                assert VISIBLE_IDS=={'production':tuple('123456789'),'test':tuple('123456789')},'Client game catalogue'
                game=BlankWindow(window,dict(KUMA));assert not game.banner.pixmap.isNull() and not game.launch.isEnabled();game.close()
                assert not QPixmap(str(banner(ROOT,'4','card'))).isNull(),'G04 game card'
                game=BlankWindow(window,dict(SANMA))
                assert not game.banner.pixmap.isNull(),'G04 header banner'
                assert game.table.rowCount()==5 and not game.launch.isEnabled(),'G04 friend tables'
                game.close()
                from nee_client.shared_assets import history_art_path
                for kind in ('card','header'):
                    assert not QPixmap(str(banner(ROOT,'9',kind))).isNull(),f'G09 {kind}'
                assert not QPixmap(str(history_art_path(ROOT,'game-9'))).isNull(),'G09 history icon'
                from nee_client.game_packages import PreviewPackages
                keys=PreviewPackages(ROOT,environment='test').keys()
                assert keys.scopes.get('g09-01')==('9','nee-python-widget-1'),'G09 publisher'
                assert not QPixmap(str(banner(ROOT,'5','card'))).isNull(),'G05 game card'
                assert not QPixmap(str(history_art_path(ROOT,'game-5'))).isNull(),'G05 history icon'
                game=BlankWindow(window,dict(WINDOG21))
                assert not game.banner.pixmap.isNull() and not game.launch.isEnabled(),'G05 startup'
                game.close()
                assert not QPixmap(str(banner(ROOT,'6','card'))).isNull(),'G06 game card'
                game=BlankWindow(window,dict(GURUGURU_QUIZ))
                assert not game.banner.pixmap.isNull() and not game.launch.isEnabled(),'G06 startup'
                game.close()
                from PySide6.QtMultimedia import QMediaPlayer, QVideoSink
                assert QMediaPlayer is not None and QVideoSink is not None,'G06 multimedia'
                from numpy.fft import rfft
                from PySide6.QtMultimedia import QAudioBufferOutput
                assert QAudioBufferOutput is not None and rfft([0, 1, 0, -1]).shape==(3,), 'G07 spectrum runtime'
                page=SlotPage(window,{'app_id':'1'});assert page.stack.currentWidget() is page.wait and not page.canvas.symbol_sheet.isNull() and not page.canvas.cabinet.isNull()
                from nee_client.slot_rules import RulesDialog
                rules=RulesDialog(window,page);assert len(rules.pay_labels)==6 and rules.scroll.widget() is not None;rules.close()
                page.begin_close();assert page.wait.title.text()=='Thank you.' and not page.canvas.timer.isActive();page.stop_audio();page.close()
                checked[0]=bool(window.initialized and window.tabs.count()==3 and not window.windowIcon().isNull() and not any(name.startswith(('PySide6.QtWebEngine','PySide6.QtWebChannel')) for name in sys.modules))
                window.close()
            window.ready.connect(inspect);window.show();QTimer.singleShot(15000,app.quit);app.exec();return outcome[0]
    from nee_client.profiles import from_arguments
    try:from_arguments(sys.argv[1:])
    except Exception as error:
        from PySide6.QtWidgets import QApplication,QMessageBox
        from nee_client.model import message
        app=QApplication.instance() or QApplication([])
        from nee_client.appearance import install_light_palette
        install_light_palette(app)
        QMessageBox.warning(None,'テスト用Client',message(getattr(error,'code','TEST_PROFILE_INVALID')));return 2
    from nee_client.gui import main as run
    return run(ROOT)

def run():
    # Dispatch before interpreting any switches inside literal resource text.
    if len(sys.argv)>1 and sys.argv[1].startswith('--resource-'):
        from nee_client.resource_cli import main as resource_main
        return resource_main(sys.argv[1:], ROOT)
    log=os.environ.get('NEE_CLIENT_SELF_CHECK_LOG') if '--self-check' in sys.argv else None
    if not log:
        return main()
    with Path(log).open('w',encoding='utf-8') as report, redirect_stderr(report):
        try:
            outcome=main()
        except Exception:
            traceback.print_exc(file=report)
            outcome=1
        print(f'Client self-check exit code: {outcome}',file=report)
        return outcome


if __name__=='__main__':raise SystemExit(run())
