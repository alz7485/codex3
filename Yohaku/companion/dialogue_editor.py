"""Structured editor for the same JSON document used by the conversation engine."""
from copy import deepcopy
import json

from PySide6.QtCore import Qt, QTime, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QFormLayout, QHBoxLayout,
    QLineEdit, QListWidget, QDoubleSpinBox, QMainWindow, QMessageBox, QPlainTextEdit, QScrollArea, QSpinBox, QTimeEdit,
    QSplitter, QTabWidget, QVBoxLayout, QWidget)

from .dialogue import DialogueError, KINDS, VOICE_NAMES, defaults, read_document, validate
from .core import CHARACTERS
from .characters import profile_for
from .motion import EXPRESSION_FRAMES
from .metrics import METRICS
from .system_dialogue import SYSTEM_LABELS,system_defaults,system_fields
from .ui import box, button, label

EXPRESSION_LABELS = dict(zip(EXPRESSION_FRAMES, ('通常', 'まばたき', '笑顔', 'お知らせ', '考え中', '眠そう',
    '得意げ', '気遣い', 'ウインク', '大笑い', '首かしげ', 'くつろぎ', 'うなずき', '発話', '挨拶', '伸び',
    '正面', '正面・まばたき', '正面・困る', '正面・怒る')))


def spin(minimum, maximum, suffix=''):
    result = QSpinBox()
    result.setRange(minimum, maximum)
    result.setSuffix(suffix)
    return result


class DialogueEditor(QMainWindow):
    saved = Signal()

    def __init__(self, store, context_options=None):
        super().__init__()
        self.store = store
        if context_options is None:
            from .context_options import ContextOptionsStore
            context_options=ContextOptionsStore(store.path.with_name('context_options.json'))
        self.context_options=context_options
        self.loading = True
        self.dirty = False
        self.draft = deepcopy(store.data)
        self.system_fallback=system_defaults()
        self.setWindowTitle('Yohaku — 会話の編集')
        self.resize(1020, 800)
        self.setMinimumSize(800, 620)
        root = QWidget(objectName='panel')
        self.setCentralWidget(root)
        layout = box(root, 22, 12)
        layout.addWidget(label('言葉も、話しかけるタイミングも。', 'heading'))
        layout.addWidget(label('編集後に「保存して反映」を押すと、このPCの会話にすぐ反映します。', 'muted', True))
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        self.build_phrases()
        self.build_rules()
        self.build_options()
        row = QHBoxLayout()
        row.addWidget(button('JSONを読み込む', self.import_json))
        row.addWidget(button('JSONを書き出す', self.export_json))
        row.addWidget(button('初期値へ戻す', self.reset_defaults))
        row.addStretch()
        row.addWidget(button('変更を取り消す', self.revert))
        self.save_button = button('保存して反映', self.save, 'primary')
        row.addWidget(self.save_button)
        layout.addLayout(row)
        self.status = label('', 'muted', True)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.status)
        self.path_label = label(f'保存先：{store.path}', 'muted', True)
        layout.addWidget(self.path_label)
        self.populate()
        self.status.setText(store.error or 'JSON形式で保存します。直前の保存内容は .json.bak に残します。')

    def mark_dirty(self):
        if not self.loading:
            self.dirty = True
            self.status.setText('編集中です。保存すると反映されます。')

    def build_phrases(self):
        page = QWidget()
        outer = box(page, 12, 10)
        row = QHBoxLayout()
        row.addWidget(label('性格'))
        self.voice = QComboBox()
        self.voice.addItems(VOICE_NAMES)
        self.voice.setAccessibleName('編集する性格')
        self.voice.currentIndexChanged.connect(self.load_phrases)
        row.addWidget(self.voice)
        row.addStretch()
        outer.addLayout(row)
        split = QSplitter()
        self.phrase_topics = QListWidget()
        self.phrase_topics.setAccessibleName('会話の話題')
        self.phrase_topics.currentRowChanged.connect(self.load_phrases)
        split.addWidget(self.phrase_topics)
        content = QWidget()
        layout = box(content, 12, 8)
        self.lines = QListWidget()
        self.lines.setAccessibleName('セリフ一覧')
        self.lines.currentRowChanged.connect(self.load_line)
        layout.addWidget(self.lines, 1)
        row = QHBoxLayout()
        row.addWidget(button('セリフを追加', self.add_line))
        self.remove_line_button = button('このセリフを削除', self.remove_line)
        row.addWidget(self.remove_line_button)
        row.addStretch()
        layout.addLayout(row)
        layout.addWidget(label('選択したセリフ（改行も使えます）', 'section'))
        self.line_edit = QPlainTextEdit()
        self.line_edit.setAccessibleName('セリフの本文')
        self.line_edit.setMaximumHeight(150)
        self.line_edit.textChanged.connect(self.update_line)
        layout.addWidget(self.line_edit)
        self.phrase_hint=label('', 'muted', True);layout.addWidget(self.phrase_hint)
        split.addWidget(content)
        split.setSizes([240, 650])
        outer.addWidget(split)
        self.tabs.addTab(page, '会話文')

    def build_rules(self):
        page = QWidget()
        layout = QHBoxLayout(page)
        left = QWidget()
        left_box = box(left, 0, 8)
        self.rule_list = QListWidget()
        self.rule_list.setAccessibleName('発生ルール一覧')
        self.rule_list.currentRowChanged.connect(self.load_rule)
        left_box.addWidget(self.rule_list)
        row = QHBoxLayout()
        row.addWidget(button('話題を追加', self.add_rule))
        self.remove_rule_button = button('削除', self.remove_rule)
        row.addWidget(self.remove_rule_button)
        left_box.addLayout(row)
        layout.addWidget(left, 1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        fields = QWidget(objectName='page')
        form = QFormLayout(fields)
        self.rule_form = form
        form.setSpacing(12)
        self.rule_label = QLineEdit()
        self.rule_label.setMaxLength(60)
        self.rule_enabled = QCheckBox('この話題を使う')
        self.rule_trigger = label('')
        self.expression = QComboBox()
        for key, text in EXPRESSION_LABELS.items():
            self.expression.addItem(text, key)
        self.weight = spin(1, 100)
        self.priority = spin(0, 5)
        self.priority.setToolTip('0は通常。未発言を優先する選択方式でも、追加の抽選枠を持ちます。')
        self.cooldown = spin(0, 1440, ' 分')
        self.kind = QComboBox()
        for key, text in KINDS.items():
            self.kind.addItem(text, key)
        self.start_time, self.end_time = time_edit(), time_edit()
        self.days = [QCheckBox(day) for day in ('月', '火', '水', '木', '金', '土', '日')]
        self.day_row = day_row = QWidget()
        row = QHBoxLayout(day_row)
        row.setContentsMargins(0, 0, 0, 0)
        for day in self.days:
            row.addWidget(day)
        self.minimum = spin(0, 43200, ' 分')
        self.maximum = spin(0, 43200, ' 分')
        self.no_maximum = QCheckBox('上限なし')
        self.first_only = QCheckBox('起動後、最初の会話だけで使う')
        self.metric_selector = QComboBox()
        for key, title in METRICS.items(): self.metric_selector.addItem(title, key)
        self.ratio_denominator=QComboBox()
        for key,title in METRICS.items():self.ratio_denominator.addItem(title,key)
        self.ratio_total=QDoubleSpinBox();self.ratio_total.setRange(.001,100000);self.ratio_total.setDecimals(3);self.ratio_total.setValue(120)
        self.ratio_denominator.setToolTip('分子と同じ単位の全体量を選びます。分子が分母を超える値や取得不能な値では成立しません。')
        self.ratio_total.setToolTip('分母がこの量に達してから割合を判定します。単位は選んだ分母の集計値と同じです。')
        self.metric_minimum, self.metric_maximum = QDoubleSpinBox(), QDoubleSpinBox()
        for field in (self.metric_minimum, self.metric_maximum):
            field.setRange(-43200, 100000)
            field.setDecimals(3)
        self.details = QPlainTextEdit()
        self.details.setMaximumHeight(170)
        self.details.setAccessibleName('AND ORの詳細条件JSON配列')
        self.duration=spin(0,1440,' 分');self.event_window=spin(1,60,' 分');self.event_window.setValue(10)
        self.idle_length=spin(1,1440,' 分');self.idle_length.setValue(30)
        self.to_minimum,self.to_maximum=QDoubleSpinBox(),QDoubleSpinBox()
        for field in (self.to_minimum,self.to_maximum):field.setRange(-43200,100000);field.setDecimals(3)
        self.to_maximum.setValue(50);self.to_no_maximum=QCheckBox('変化後は上限なし')
        self.target_selector=QComboBox();self.target_state=QComboBox()
        for title,key in [('今日の記録にある','opened_today'),('今日の記録にない','not_opened_today'),('記録回数の範囲','count_range')]:self.target_state.addItem(title,key)
        self.business_expected=QComboBox();self.business_expected.addItem('営業日',True);self.business_expected.addItem('休日',False)
        for title, widget in [('話題名', self.rule_label), ('有効・無効', self.rule_enabled), ('発生方法', self.rule_trigger),
                              ('表情', self.expression), ('出現しやすさ', self.weight), ('少し優先する（0〜5）', self.priority), ('同じ話題の間隔', self.cooldown),
                              ('発生条件', self.kind), ('集計値', self.metric_selector), ('集計値の下限', self.metric_minimum), ('集計値の上限', self.metric_maximum), ('詳細条件JSON配列', self.details), ('開始時刻', self.start_time), ('終了時刻', self.end_time),
                              ('曜日', day_row), ('経過／開始までの下限', self.minimum), ('上限', self.maximum),
                              ('', self.no_maximum), ('', self.first_only)]:
            widget.setAccessibleName(title or widget.text())
            form.addRow(title, widget)
        for title,widget in [('継続時間',self.duration),('変化後の下限',self.to_minimum),('変化後の上限',self.to_maximum),
                ('',self.to_no_maximum),('操作なし時間',self.idle_length),('発生後に話せる期間',self.event_window),
                ('対象ファイル・フォルダー',self.target_selector),('記録の状態',self.target_state),('営業日・休日',self.business_expected)]:
            widget.setAccessibleName(title or widget.text());form.addRow(title,widget)
        for title,widget in [('割合の分母',self.ratio_denominator),('分母の最低計測量（分母と同じ単位）',self.ratio_total)]:
            widget.setAccessibleName(title);form.addRow(title,widget)
        form.addRow(label('対象ファイルと会社休日は設定の「休日・対象ファイル・話題の表示」で登録します。履歴記録がオフなら対象ファイルの条件は成立しません。変化後の発言は1回だけで、未表示のまま期間を過ぎると見送ります。','muted',True))
        form.addRow(label('時間帯は開始を含み終了を含みません。同時刻なら終日。曜日と時刻はPCのローカル設定です。予定の前後はOutlook接続時だけ候補になります。', 'muted', True))
        form.addRow(label('出現しやすさは同じ優先度の候補内で使います。「呼びかけ」と「予定のお知らせ」は個別の操作・通知に対応します。', 'muted', True))
        scroll.setWidget(fields)
        layout.addWidget(scroll, 2)
        self.tabs.addTab(page, '発生ルール')
        self.rule_label.textChanged.connect(self.update_rule)
        for widget in [self.rule_enabled, *self.days, self.no_maximum, self.first_only]:
            widget.toggled.connect(self.update_rule)
        for widget in (self.weight, self.priority, self.cooldown, self.minimum, self.maximum):
            widget.valueChanged.connect(self.update_rule)
        for widget in (self.expression, self.kind):
            widget.currentIndexChanged.connect(self.update_rule)
        self.metric_selector.currentIndexChanged.connect(self.update_rule)
        self.ratio_denominator.currentIndexChanged.connect(self.update_rule)
        self.ratio_total.valueChanged.connect(self.update_rule)
        self.metric_minimum.valueChanged.connect(self.update_rule)
        self.metric_maximum.valueChanged.connect(self.update_rule)
        self.details.textChanged.connect(self.update_rule)
        self.start_time.timeChanged.connect(self.update_rule)
        self.end_time.timeChanged.connect(self.update_rule)
        for field in (self.duration,self.event_window,self.idle_length,self.to_minimum,self.to_maximum):field.valueChanged.connect(self.update_rule)
        self.to_no_maximum.toggled.connect(self.update_rule)
        for field in (self.target_selector,self.target_state,self.business_expected):field.currentIndexChanged.connect(self.update_rule)

    def refresh_targets(self):
        old_loading=self.loading;self.loading=True
        row=self.rule_list.currentRow()
        key=self.draft['rules'][row]['condition'].get('target_id','') if row>=0 else ''
        self.target_selector.clear();self.target_selector.addItem('対象を登録・選択してください','')
        for target in self.context_options.data['targets']:self.target_selector.addItem(target['label'],target['id'])
        if key and self.target_selector.findData(key)<0:self.target_selector.addItem('未登録の対象：'+key,key)
        self.target_selector.setCurrentIndex(max(0,self.target_selector.findData(key)))
        self.loading=old_loading

    def build_options(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        page = QWidget(objectName='page')
        form = QFormLayout(page)
        form.setContentsMargins(20, 20, 20, 20)
        form.setSpacing(15)
        self.options = {
            'interval_minutes': spin(1, 1440, ' 分'), 'bubble_seconds': spin(5, 300, ' 秒'),
            'meeting_lead_minutes': spin(1, 120, ' 分前'), 'repeat_window': spin(0, 64, ' 件'),
            'suppress_during_meetings': QCheckBox('予定の開催中は自動雑談をしない'),
            'avoid_consecutive_topic': QCheckBox('同じ話題を続けて選ばない'),
            'selection_policy': QComboBox(),
            'work_start': time_edit(), 'work_end': time_edit(),
            'active_threshold_seconds': spin(5, 600, ' 秒'),
            'click_reactions': QCheckBox('連打されたときに困る・怒る反応をする'),
            'click_window_seconds': spin(1, 30, ' 秒'),
            'click_concern_count': spin(2, 30, ' 回'),
            'click_angry_count': spin(3, 60, ' 回'),
            'click_recovery_seconds': spin(1, 120, ' 秒'),
            'click_repeat_seconds': spin(1, 600, ' 秒'),
        }
        self.options['selection_policy'].addItem('未使用・久しぶりの話題を優先', 'least_recent')
        self.options['selection_policy'].addItem('出現しやすさで抽選', 'weighted')
        self.options['bubble_seconds'].setToolTip('通常メッセージと呼び出しの表示時間です。通知は1分、入力フォームは自動で閉じません。')
        titles = ('自動会話の間隔', '通常メッセージの表示時間', '予定のお知らせ', '同じセリフを避ける数', '会議中', '連続する話題', '話題の選び方', '始業時刻', '定時（終業時刻）', '操作ありと判定する最終操作からの秒数',
                  'クリックへの反応', '連打を数える期間', '困る反応を始める回数', '怒る反応を始める回数', '最後のクリックから回数をリセットするまで', '同じ段階の反応を繰り返すまで')
        for (key, widget), title in zip(self.options.items(), titles):
            widget.setAccessibleName(title)
            form.addRow(title, widget)
            if isinstance(widget, QSpinBox): widget.valueChanged.connect(self.update_options)
            elif isinstance(widget, QCheckBox): widget.toggled.connect(self.update_options)
            elif isinstance(widget, QTimeEdit): widget.timeChanged.connect(self.update_options)
            else: widget.currentIndexChanged.connect(self.update_options)
        form.addRow(label('静かな時間・非表示中の停止は通常の設定に従います。', 'muted', True))
        self.profile_key = QComboBox()
        self.profile_key.addItems(list(CHARACTERS.values()))
        self.profile_voice = QComboBox()
        self.profile_voice.addItems(VOICE_NAMES)
        self.description = QLineEdit()
        self.description.setMaxLength(300)
        self.tagline = QPlainTextEdit()
        self.tagline.setMaximumHeight(90)
        form.addRow(label('キャラの性格', 'section'))
        for title, widget in [('キャラ', self.profile_key), ('基本の性格', self.profile_voice), ('性格の説明', self.description), ('代表的な一言', self.tagline)]:
            form.addRow(title, widget)
        self.profile_key.currentIndexChanged.connect(self.load_profile)
        self.profile_voice.currentIndexChanged.connect(self.update_profile)
        self.description.textChanged.connect(self.update_profile)
        self.tagline.textChanged.connect(self.update_profile)
        scroll.setWidget(page)
        self.tabs.addTab(scroll, '全体設定・性格')

    def populate(self):
        self.loading = True
        self.phrase_topics.clear()
        self.rule_list.clear()
        for rule in self.draft['rules']:
            self.phrase_topics.addItem(rule['label'])
            self.rule_list.addItem(rule['label'])
        for key,title in SYSTEM_LABELS.items():
            self.phrase_topics.addItem('操作案内：'+title)
            self.phrase_topics.item(self.phrase_topics.count()-1).setData(Qt.ItemDataRole.UserRole,key)
        for key, widget in self.options.items():
            value = self.draft['options'][key]
            if isinstance(widget, QSpinBox): widget.setValue(value)
            elif isinstance(widget, QCheckBox): widget.setChecked(value)
            elif isinstance(widget, QTimeEdit): widget.setTime(QTime.fromString(value, 'HH:mm'))
            else: widget.setCurrentIndex(widget.findData(value))
        self.loading = False
        self.phrase_topics.setCurrentRow(0)
        self.rule_list.setCurrentRow(0)
        self.load_phrases()
        self.load_rule()
        self.load_profile()
        self.dirty = False

    def bank(self,writable=False):
        row = self.phrase_topics.currentRow()
        if row < 0:
            return None
        if row>=len(self.draft['rules']):
            key=self.phrase_topics.item(row).data(Qt.ItemDataRole.UserRole)
            if writable and 'system_phrases' not in self.draft:self.draft['system_phrases']=deepcopy(self.system_fallback)
            topics=self.draft.get('system_phrases',self.system_fallback)[self.voice.currentText()]
            if writable and key not in topics:topics[key]=deepcopy(self.system_fallback[self.voice.currentText()][key])
            return topics.get(key,self.system_fallback[self.voice.currentText()][key])
        key = self.draft['rules'][row]['id']
        return self.draft['phrases'][self.voice.currentText()][key]

    def load_phrases(self, *_):
        if self.loading:
            return
        self.loading = True
        item=self.phrase_topics.currentItem();key=item.data(Qt.ItemDataRole.UserRole) if item else None
        if key in SYSTEM_LABELS:
            fields='・'.join('{'+s+'}' for s in sorted(system_fields(key))) or 'なし'
            self.phrase_hint.setText('操作案内は全7性格で編集できます。1件1〜1000文字。必要な差し込み：'+fields+'。日時・処理結果などの情報は残してください。')
        else:
            self.phrase_hint.setText('1話題1〜200件、1件1〜1000文字。{idle_minutes}・{file_name}・{file_open_count}・{hours_to_end}・{weekly_events}・{cpu_percent}・{memory_percent} 等を使えます。CPU・メモリの値は%です。')
        self.lines.clear()
        for line in self.bank() or []:
            self.lines.addItem(line.replace('\n', ' ↵ ')[:70])
        self.loading = False
        self.lines.setCurrentRow(0)
        self.load_line()

    def load_line(self, *_):
        if self.loading:
            return
        self.loading = True
        bank, row = self.bank(), self.lines.currentRow()
        self.line_edit.setPlainText(bank[row] if bank and row >= 0 else '')
        self.line_edit.setEnabled(bool(bank) and row >= 0)
        self.remove_line_button.setEnabled(bool(bank) and len(bank) > 1)
        self.loading = False

    def update_line(self):
        if self.loading:
            return
        bank, row = self.bank(writable=True), self.lines.currentRow()
        if bank is not None and row >= 0:
            bank[row] = self.line_edit.toPlainText()
            self.lines.item(row).setText(bank[row].replace('\n', ' ↵ ')[:70] or '（空のセリフ）')
            self.mark_dirty()

    def add_line(self):
        bank = self.bank(writable=True)
        if bank is not None and len(bank) < 200:
            key=self.phrase_topics.currentItem().data(Qt.ItemDataRole.UserRole)
            bank.append(bank[0] if key in SYSTEM_LABELS else '新しいセリフ')
            self.load_phrases()
            self.lines.setCurrentRow(len(bank) - 1)
            self.line_edit.selectAll()
            self.line_edit.setFocus()
            self.mark_dirty()

    def remove_line(self):
        bank, row = self.bank(writable=True), self.lines.currentRow()
        if bank and len(bank) > 1 and row >= 0:
            del bank[row]
            self.load_phrases()
            self.lines.setCurrentRow(min(row, len(bank) - 1))
            self.mark_dirty()

    def load_rule(self, *_):
        row = self.rule_list.currentRow()
        if self.loading or row < 0:
            return
        self.loading = True
        r = self.draft['rules'][row]
        self.rule_label.setText(r['label'])
        self.rule_enabled.setChecked(r['enabled'])
        self.rule_trigger.setText({'auto': '自動会話', 'click': 'キャラをクリック', 'reminder': '予定開始前のお知らせ', 'action': '操作に対する返答', 'notification': '受信を検知したら通知'}[r['trigger']])
        self.expression.setCurrentIndex(self.expression.findData(r['expression']))
        self.weight.setValue(r['weight'])
        self.priority.setValue(r.get('priority', 0))
        self.cooldown.setValue(r['cooldown_minutes'])
        c = r['condition']
        self.kind.setCurrentIndex(self.kind.findData(c['kind']))
        self.start_time.setTime(QTime.fromString(c.get('start', '09:00'), 'HH:mm'))
        self.end_time.setTime(QTime.fromString(c.get('end', '18:00'), 'HH:mm'))
        for index, day in enumerate(self.days): day.setChecked(index in c.get('days', []))
        self.minimum.setValue(c.get('minimum_minutes', 0))
        self.maximum.setValue(c.get('maximum_minutes') or 0)
        self.no_maximum.setChecked(c.get('maximum_minutes') is None)
        self.first_only.setChecked(c.get('first_only', False))
        self.metric_selector.setCurrentIndex(max(0, self.metric_selector.findData(c.get('numerator',c.get('metric','daily_active_minutes' if c['kind']=='metric_ratio' else 'idle_minutes')))))
        self.ratio_denominator.setCurrentIndex(max(0,self.ratio_denominator.findData(c.get('denominator','observed_minutes'))))
        self.ratio_total.setValue(c.get('minimum_total',120))
        self.metric_minimum.setValue(c.get('minimum', 0))
        self.metric_maximum.setValue(c.get('maximum') or 0)
        if c['kind'] in ('metric_range','metric_sustained','metric_transition','watched_file','metric_ratio'): self.no_maximum.setChecked(c.get('maximum') is None)
        self.duration.setValue(c.get('duration_minutes',0));self.event_window.setValue(c.get('window_minutes',10))
        self.idle_length.setValue(c.get('idle_minutes',30))
        self.to_minimum.setValue(c.get('to_minimum',0));self.to_maximum.setValue(c.get('to_maximum',50) or 0)
        self.to_no_maximum.setChecked(c.get('to_maximum',50) is None)
        self.refresh_targets()
        self.target_state.setCurrentIndex(max(0,self.target_state.findData(c.get('state','opened_today'))))
        self.business_expected.setCurrentIndex(0 if c.get('expected',True) else 1)
        children = c.get('conditions', [{'kind': 'metric_range', 'metric': 'idle_minutes', 'minimum': 5, 'maximum': None}])
        self.details.setPlainText(children if isinstance(children, str) else json.dumps(children, ensure_ascii=False, indent=2))
        self.remove_rule_button.setEnabled(r['trigger'] == 'auto' and r['id'] != 'chat')
        self.loading = False
        self.enable_condition_fields()

    def enable_condition_fields(self):
        r = self.draft['rules'][self.rule_list.currentRow()]
        automatic = r['trigger'] == 'auto'
        kind = self.kind.currentData()
        self.kind.setEnabled(automatic)
        self.weight.setEnabled(automatic)
        self.priority.setEnabled(automatic)
        self.cooldown.setEnabled(automatic)
        self.start_time.setEnabled(automatic and kind == 'time_range')
        self.end_time.setEnabled(automatic and kind == 'time_range')
        for day in self.days: day.setEnabled(automatic and kind == 'weekday')
        ranged = automatic and kind in ('session_range', 'before_meeting', 'after_meeting')
        self.minimum.setEnabled(ranged)
        self.maximum.setEnabled(ranged and (kind != 'session_range' or not self.no_maximum.isChecked()))
        metric_kind=kind in ('metric_range','metric_sustained','metric_transition','metric_ratio')
        self.rule_form.labelForField(self.metric_selector).setText('割合の分子' if kind=='metric_ratio' else '集計値')
        self.rule_form.labelForField(self.metric_minimum).setText('割合の下限（%）' if kind=='metric_ratio' else '変化前の下限' if kind=='metric_transition' else '記録回数の下限' if kind=='watched_file' else '集計値の下限')
        self.rule_form.labelForField(self.metric_maximum).setText('割合の上限（%）' if kind=='metric_ratio' else '変化前の上限' if kind=='metric_transition' else '記録回数の上限' if kind=='watched_file' else '集計値の上限')
        for field in (self.metric_selector, self.metric_minimum, self.metric_maximum):
            field.setAccessibleName(self.rule_form.labelForField(field).text())
        for field in (self.metric_minimum, self.metric_maximum):
            field.setAccessibleDescription('0〜100%で指定します。' if kind == 'metric_ratio' else '')
        count_kind=kind=='watched_file' and self.target_state.currentData()=='count_range'
        self.no_maximum.setEnabled(automatic and (kind=='session_range' or metric_kind or count_kind))
        self.metric_maximum.setEnabled(not self.no_maximum.isChecked())
        self.first_only.setEnabled(automatic and kind == 'session_range')
        for widget, visible in [(self.weight, automatic), (self.priority, automatic), (self.cooldown, automatic), (self.kind, automatic),
                (self.start_time, automatic and kind == 'time_range'), (self.end_time, automatic and kind == 'time_range'),
                (self.day_row, automatic and kind == 'weekday'), (self.minimum, ranged), (self.maximum, ranged),
                (self.no_maximum, automatic and (kind=='session_range' or metric_kind or count_kind)),
                (self.metric_selector, automatic and metric_kind), (self.metric_minimum, automatic and (metric_kind or count_kind)),
                (self.ratio_denominator,automatic and kind=='metric_ratio'),(self.ratio_total,automatic and kind=='metric_ratio'),
                (self.metric_maximum, automatic and (metric_kind or count_kind)), (self.details, automatic and kind in ('all', 'any')), (self.first_only, automatic and kind == 'session_range'),
                (self.duration,automatic and kind in ('metric_sustained','metric_transition')),
                (self.to_minimum,automatic and kind=='metric_transition'),(self.to_maximum,automatic and kind=='metric_transition'),
                (self.to_no_maximum,automatic and kind=='metric_transition'),(self.idle_length,automatic and kind=='idle_return'),
                (self.event_window,automatic and kind in ('metric_transition','idle_return')),
                (self.target_selector,automatic and kind=='watched_file'),(self.target_state,automatic and kind=='watched_file'),
                (self.business_expected,automatic and kind=='business_day')]:
            self.rule_form.setRowVisible(widget, visible)
        self.to_maximum.setEnabled(not self.to_no_maximum.isChecked())

    def update_rule(self, *_):
        row = self.rule_list.currentRow()
        if self.loading or row < 0:
            return
        r = self.draft['rules'][row]
        c = {'kind': self.kind.currentData()}
        if c['kind'] in ('metric_range','metric_sustained','metric_transition'):
            c.update(metric=self.metric_selector.currentData(), minimum=self.metric_minimum.value(),
                     maximum=None if self.no_maximum.isChecked() else self.metric_maximum.value())
            if c['kind'] in ('metric_sustained','metric_transition'):c['duration_minutes']=self.duration.value()
            if c['kind']=='metric_transition':c.update(to_minimum=self.to_minimum.value(),to_maximum=None if self.to_no_maximum.isChecked() else self.to_maximum.value(),window_minutes=self.event_window.value())
        elif c['kind']=='metric_ratio':
            c.update(numerator=self.metric_selector.currentData(),denominator=self.ratio_denominator.currentData(),minimum_total=self.ratio_total.value(),minimum=self.metric_minimum.value(),maximum=None if self.no_maximum.isChecked() else self.metric_maximum.value())
        elif c['kind']=='idle_return':c.update(idle_minutes=self.idle_length.value(),window_minutes=self.event_window.value())
        elif c['kind']=='watched_file':c.update(target_id=self.target_selector.currentData() or '',state=self.target_state.currentData(),minimum=int(self.metric_minimum.value()),maximum=None if self.no_maximum.isChecked() else int(self.metric_maximum.value()))
        elif c['kind']=='business_day':c['expected']=self.business_expected.currentData()
        elif c['kind'] in ('all', 'any'):
            text = self.details.toPlainText()
            try:
                c['conditions'] = json.loads(text)
            except (json.JSONDecodeError, RecursionError):
                c['conditions'] = text  # Preserve the draft; validation blocks saving it.
        elif c['kind'] == 'time_range':
            c.update(start=self.start_time.time().toString('HH:mm'), end=self.end_time.time().toString('HH:mm'))
        elif c['kind'] == 'weekday':
            c['days'] = [i for i, day in enumerate(self.days) if day.isChecked()]
        elif c['kind'] in ('session_range', 'before_meeting', 'after_meeting'):
            c.update(minimum_minutes=self.minimum.value(), maximum_minutes=None if c['kind'] == 'session_range' and self.no_maximum.isChecked() else self.maximum.value())
            if c['kind'] == 'session_range': c['first_only'] = self.first_only.isChecked()
        r.update(label=self.rule_label.text(), enabled=self.rule_enabled.isChecked(), expression=self.expression.currentData(),
                 weight=self.weight.value(), priority=self.priority.value(), cooldown_minutes=self.cooldown.value(), condition=c)
        self.rule_list.item(row).setText(r['label'] or '（話題名なし）')
        self.phrase_topics.item(row).setText(r['label'] or '（話題名なし）')
        self.enable_condition_fields()
        self.mark_dirty()

    def add_rule(self):
        if len(self.draft['rules']) >= 200:
            return
        keys = {r['id'] for r in self.draft['rules']}
        key = next(f'custom_{i}' for i in range(1, 201) if f'custom_{i}' not in keys)
        self.draft['rules'].append(dict(id=key, label='新しい話題', enabled=True, trigger='auto',
            condition={'kind': 'always'}, expression='happy', weight=1, cooldown_minutes=60))
        for bank in self.draft['phrases'].values(): bank[key] = ['ひと息つきませんか。']
        self.populate()
        self.rule_list.setCurrentRow(len(self.draft['rules']) - 1)
        self.phrase_topics.setCurrentRow(len(self.draft['rules']) - 1)
        self.mark_dirty()

    def remove_rule(self):
        row = self.rule_list.currentRow()
        if row >= 0 and self.draft['rules'][row]['trigger'] == 'auto' and self.draft['rules'][row]['id'] != 'chat':
            key = self.draft['rules'].pop(row)['id']
            for bank in self.draft['phrases'].values(): del bank[key]
            self.populate()
            self.mark_dirty()

    def load_profile(self, *_):
        if self.loading:
            return
        self.loading = True
        profile = profile_for(self.draft['profiles'], tuple(CHARACTERS)[self.profile_key.currentIndex()])
        self.profile_voice.setCurrentText(profile['voice'])
        self.description.setText(profile['description'])
        self.tagline.setPlainText(profile['tagline'])
        self.loading = False

    def update_profile(self, *_):
        if not self.loading:
            self.draft['profiles'][tuple(CHARACTERS)[self.profile_key.currentIndex()]] = dict(voice=self.profile_voice.currentText(),
                description=self.description.text(), tagline=self.tagline.toPlainText())
            self.mark_dirty()

    def update_options(self, *_):
        if self.loading:
            return
        for key, widget in self.options.items():
            self.draft['options'][key] = widget.value() if isinstance(widget, QSpinBox) else widget.isChecked() if isinstance(widget, QCheckBox) else widget.time().toString('HH:mm') if isinstance(widget, QTimeEdit) else widget.currentData()
        self.mark_dirty()

    def save(self):
        try:
            self.store.save(self.draft)
        except (OSError, DialogueError) as error:
            self.status.setText(f'保存できませんでした。変更は反映していません。{error}')
            return False
        self.dirty = False
        self.status.setText('JSONに保存し、会話へ反映しました。')
        self.saved.emit()
        return True

    def revert(self):
        try:
            self.store.reload_if_changed()
        except (OSError, DialogueError) as error:
            self.status.setText(f'再読み込みできませんでした。{error}')
            return
        from .context_options import ContextOptionsStore
        self.context_options = ContextOptionsStore(self.context_options.path)
        self.refresh_targets()
        self.draft = deepcopy(self.store.data)
        self.populate()
        self.status.setText('保存済みの内容に戻しました。')

    def reset_defaults(self):
        self.draft = defaults()
        self.populate()
        self.mark_dirty()
        self.status.setText('初期値を編集中です。「保存して反映」で確定します。')

    def import_json(self):
        path, _ = QFileDialog.getOpenFileName(self, '会話JSONを読み込む', '', '会話JSON (*.json *.json.bak);;すべてのファイル (*)')
        if not path:
            return
        try:
            candidate = read_document(path)
        except (OSError, DialogueError) as error:
            self.status.setText(f'読み込めません。編集中の内容は変更していません。{error}')
            return
        self.draft = candidate
        self.populate()
        self.mark_dirty()
        self.status.setText('JSONを読み込みました。「保存して反映」でこのPCの会話に使います。')

    def export_json(self):
        try:
            candidate = validate(self.draft)
        except DialogueError as error:
            self.status.setText(str(error))
            return
        path, _ = QFileDialog.getSaveFileName(self, '会話JSONを書き出す', 'Yohaku-conversation.json', 'JSON (*.json)')
        if path:
            try:
                from pathlib import Path
                target = Path(path)
                if target.resolve() == self.store.path.resolve():
                    self.status.setText('使用中のJSONには「保存して反映」で保存してください。')
                    return
                from .dialogue import document_text
                target.write_text(document_text(candidate), encoding='utf-8', newline='\n')
                self.status.setText('JSONを書き出しました。現在の会話への反映は「保存して反映」で行います。')
            except OSError as error:
                self.status.setText(f'書き出せませんでした。{error}')

    def closeEvent(self, event):
        if self.dirty:
            result = QMessageBox.question(self, '会話の編集', '編集内容を保存しますか？',
                QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel)
            if result == QMessageBox.StandardButton.Cancel or (result == QMessageBox.StandardButton.Save and not self.save()):
                event.ignore()
                return
            if result == QMessageBox.StandardButton.Discard:
                self.revert()
        event.accept()


def time_edit():
    result = QTimeEdit()
    result.setDisplayFormat('HH:mm')
    return result
