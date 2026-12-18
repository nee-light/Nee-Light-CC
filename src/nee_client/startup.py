"""Shared first-run / reconfigure artwork and six-language copy."""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QDialog, QVBoxLayout, QComboBox, QDialogButtonBox
from .widgets import Art, label, STYLE
from .shared_assets import neeko_path

LANGUAGES = (('ja','日本語'), ('en','English'), ('es','Español'), ('ko','한국어'), ('zh','中文'), ('ru','Русский'))
LANGUAGE_LABELS = {
 'ja': '言語：{}', 'en': 'Language: {}', 'es': 'Idioma: {}',
 'ko': '언어: {}', 'zh': '语言：{}', 'ru': 'Язык: {}',
}

def language_label(code):
    names = dict(LANGUAGES)
    selected = code if code in names else 'ja'
    return LANGUAGE_LABELS[selected].format(names[selected])

COPY = {
 'ja':'2017年12月にプロジェクトは開始されました。2027年は10年目になります。',
 'en':'The project began in December 2017. In 2027, we celebrate our 10th year.',
 'es':'El proyecto comenzó en diciembre de 2017. En 2027 celebramos nuestro décimo año.',
 'ko':'이 프로젝트는 2017년 12월에 시작되었습니다. 2027년에는 10년째를 맞이합니다.',
 'zh':'本项目于2017年12月启动。2027年，我们迎来项目的第十年。',
 'ru':'Проект стартовал в декабре 2017 года. В 2027 году мы отмечаем десятый год проекта.'}
RESET = dict(zip(('ja','en','es','ko','zh','ru'), ('再設定','Reconfigure','Reconfigurar','다시 설정','重新设置','Повторная настройка')))

UPDATE_COPY={
 'ja':'接続先Coreに対応するため、Clientのアップデートが必要です。',
 'en':'Update the Client to connect to this Core version.',
 'es':'Actualiza el Client para conectarte a esta versión del Core.',
 'ko':'이 Core에 연결하려면 Client를 업데이트해 주세요.',
 'zh':'请更新 Client，以连接此版本的 Core。',
 'ru':'Для подключения к этой версии Core обновите Client.'}

def update_notice(owner,error):
    from . import VERSION,CORE_RELEASE
    from PySide6.QtWidgets import QPushButton
    language=owner.controller.settings.get('language','ja');d=QDialog(owner);d.setAttribute(Qt.WA_DeleteOnClose,True);d.setWindowTitle('Client Update');d.setObjectName('startup-update-notice');d.resize(740,480);box=QVBoxLayout(d)
    box.addWidget(Art(neeko_path(owner.root,'neeko_021'),250))
    box.addWidget(label(UPDATE_COPY.get(language,UPDATE_COPY['ja']),17,wrap=True,name='compatibility-message'))
    box.addWidget(label('Client '+VERSION+' / Core contract '+CORE_RELEASE+'\n'+('Core / required: '+str(error.get('required_version')) if error.get('required_version') else str(error.get('code',''))),13,wrap=True))
    close=QPushButton('OK');close.clicked.connect(d.accept);box.addWidget(close);d.setWindowModality(Qt.WindowModal);owner.compatibility_dialog=d;d.show()

class Startup(QDialog):
    DURATION_MS = 3500
    def __init__(self, root, language='ja', choose=False, reconfigure=False, parent=None):
        super().__init__(parent)
        self.language = language if language in COPY else 'ja'
        self.reconfigure = reconfigure
        self.setObjectName('startup-language');self.setWindowTitle('NEETCOIN Project — Language')
        self.setStyleSheet(STYLE);self.resize(800,650)
        box = QVBoxLayout(self);box.setContentsMargins(16,16,16,16)
        self.art = Art(neeko_path(root,'neeko_021'),420)
        self.art.setMinimumHeight(100);self.art.setObjectName('startup-image');box.addWidget(self.art,1)
        self.description = label(COPY[self.language],16,wrap=True,name='startup-description')
        self.description.setContentsMargins(64,10,48,10)
        self.description.setMinimumHeight(52)
        box.addWidget(self.description)
        self.choice_label = label('Language / 言語',13);box.addWidget(self.choice_label)
        self.choices=QComboBox();self.choices.setObjectName('startup-language-choice')
        for code,title in LANGUAGES:self.choices.addItem(title,code)
        self.choices.setCurrentIndex(next(i for i,x in enumerate(LANGUAGES) if x[0]==self.language))
        self.choices.currentIndexChanged.connect(self.select);box.addWidget(self.choices)
        self.buttons=QDialogButtonBox(QDialogButtonBox.Ok | (QDialogButtonBox.Cancel if reconfigure else QDialogButtonBox.NoButton));box.addWidget(self.buttons)
        self.buttons.accepted.connect(self.confirm);self.buttons.rejected.connect(self.reject)
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.timeout.connect(self.accept)
        self.choose=choose
        if not choose:self.countdown()
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'art'):self.art.setFixedHeight(max(100,min(420,self.height()-(200 if getattr(self,'choose',True) else 80))))
    def select(self,*_):
        self.language=self.choices.currentData();self.description.setText(COPY[self.language])
    def confirm(self):
        self.select()
        if self.reconfigure:self.accept()
        else:self.choose=False;self.countdown()
    def countdown(self):
        self.choice_label.hide();self.choices.hide();self.buttons.hide();self.resize(800,550);self.timer.start(self.DURATION_MS)
