import os
import json
import secrets
import random
import string
from datetime import datetime, timezone
from functools import wraps

from flask import Flask, render_template, request, redirect, url_for, session, flash, abort
from flask_sqlalchemy import SQLAlchemy

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

app = Flask(__name__)
app.config['SECRET_KEY'] = os.getenv('SECRET_KEY', secrets.token_hex(32))
app.config['SQLALCHEMY_DATABASE_URI'] = os.getenv('DATABASE_URL', 'sqlite:///' + os.path.join(BASE_DIR, 'ballot.db'))
# Render/Railway sometimes provide postgres://; SQLAlchemy expects postgresql://
if app.config['SQLALCHEMY_DATABASE_URI'].startswith('postgres://'):
    app.config['SQLALCHEMY_DATABASE_URI'] = app.config['SQLALCHEMY_DATABASE_URI'].replace('postgres://', 'postgresql://', 1)
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)

ADMIN_PASSWORD = os.getenv('ADMIN_PASSWORD', 'ChangeMe123!')
TV_SERIALS = ['263E', '405M', '402L', '067B', '538F', '221K', '324M', '4007']


class EventState(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    current_round = db.Column(db.Integer, nullable=False, default=0)  # 0 setup, 1 order ballot, 2 TV ballot, 3 complete
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))


class Participant(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    access_code = db.Column(db.String(12), unique=True, nullable=False, index=True)
    order_number = db.Column(db.Integer, unique=True, nullable=True)
    round1_card = db.Column(db.Integer, nullable=True)
    round2_card = db.Column(db.Integer, nullable=True)
    result_type = db.Column(db.String(20), nullable=True)  # TV / NO_TV
    tv_serial = db.Column(db.String(20), nullable=True)
    round1_at = db.Column(db.DateTime, nullable=True)
    round2_at = db.Column(db.DateTime, nullable=True)


class BallotCard(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    round_no = db.Column(db.Integer, nullable=False, index=True)
    position = db.Column(db.Integer, nullable=False)
    payload = db.Column(db.String(120), nullable=False)
    claimed_by = db.Column(db.Integer, db.ForeignKey('participant.id'), nullable=True)
    __table_args__ = (db.UniqueConstraint('round_no', 'position', name='uq_round_position'),)


class AuditLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    action = db.Column(db.String(80), nullable=False)
    detail = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))


def state():
    s = EventState.query.first()
    if not s:
        s = EventState(current_round=0)
        db.session.add(s)
        db.session.commit()
    return s


def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get('is_admin'):
            return redirect(url_for('admin_login'))
        return fn(*args, **kwargs)
    return wrapper


def generate_code():
    alphabet = string.ascii_uppercase + string.digits
    while True:
        code = ''.join(secrets.choice(alphabet) for _ in range(6))
        if not Participant.query.filter_by(access_code=code).first():
            return code


def prepare_round_cards(round_no, participant_count):
    """Create exactly one hidden card per participant for the requested round."""
    BallotCard.query.filter_by(round_no=round_no).delete()

    if participant_count < 1:
        return

    rng = random.SystemRandom()

    if round_no == 1:
        payloads = [str(i) for i in range(1, participant_count + 1)]
    elif round_no == 2:
        tv_count = min(len(TV_SERIALS), participant_count)
        selected_tv_serials = rng.sample(TV_SERIALS, tv_count)
        no_tv_count = participant_count - tv_count

        payloads = [json.dumps({'type': 'TV', 'serial': serial}) for serial in selected_tv_serials]
        payloads += [json.dumps({'type': 'NO_TV'}) for _ in range(no_tv_count)]
    else:
        return

    rng.shuffle(payloads)
    for pos, payload in enumerate(payloads, start=1):
        db.session.add(BallotCard(round_no=round_no, position=pos, payload=payload))


def all_round1_done():
    participant_count = Participant.query.count()
    return participant_count > 0 and Participant.query.filter(Participant.order_number.is_(None)).count() == 0


def all_round2_done():
    participant_count = Participant.query.count()
    return participant_count > 0 and Participant.query.filter(Participant.result_type.is_(None)).count() == 0


def current_round2_participant():
    return Participant.query.filter(Participant.order_number.isnot(None), Participant.result_type.is_(None)).order_by(Participant.order_number.asc()).first()


@app.route('/')
def home():
    s = state()
    participant_count = Participant.query.count()
    return render_template(
        'home.html',
        state=s,
        count=participant_count,
        tv_count=min(len(TV_SERIALS), participant_count),
        no_tv_count=max(0, participant_count - len(TV_SERIALS)),
        tv_available=len(TV_SERIALS),
    )


@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    if request.method == 'POST':
        if secrets.compare_digest(request.form.get('password', ''), ADMIN_PASSWORD):
            session['is_admin'] = True
            return redirect(url_for('admin_dashboard'))
        flash('Incorrect admin password.', 'error')
    return render_template('admin_login.html')


@app.route('/admin/logout')
def admin_logout():
    session.clear()
    return redirect(url_for('home'))


@app.route('/admin')
@admin_required
def admin_dashboard():
    s = state()
    participants = Participant.query.order_by(Participant.order_number.is_(None), Participant.order_number.asc(), Participant.id.asc()).all()
    current = current_round2_participant() if s.current_round == 2 else None
    participant_count = len(participants)
    return render_template(
        'admin.html', state=s, participants=participants, current=current,
        total=participant_count,
        tv_count=min(len(TV_SERIALS), participant_count),
        no_tv_count=max(0, participant_count - len(TV_SERIALS)),
        tv_available=len(TV_SERIALS),
        r1_done=all_round1_done(), r2_done=all_round2_done()
    )


@app.route('/admin/setup', methods=['POST'])
@admin_required
def admin_setup():
    s = state()
    if s.current_round not in (0, 3) and Participant.query.count() > 0:
        flash('Reset the existing ballot before creating a new one.', 'error')
        return redirect(url_for('admin_dashboard'))

    raw = request.form.get('names', '')
    names = [line.strip() for line in raw.splitlines() if line.strip()]
    if len(names) < 1:
        flash('Enter at least one participant name.', 'error')
        return redirect(url_for('admin_dashboard'))
    if len(set(n.lower() for n in names)) != len(names):
        flash('Participant names must be unique.', 'error')
        return redirect(url_for('admin_dashboard'))

    BallotCard.query.delete()
    Participant.query.delete()
    AuditLog.query.delete()
    s.current_round = 0

    for name in names:
        db.session.add(Participant(name=name, access_code=generate_code()))

    participant_count = len(names)
    tv_count = min(len(TV_SERIALS), participant_count)
    no_tv_count = participant_count - tv_count

    prepare_round_cards(1, participant_count)
    prepare_round_cards(2, participant_count)
    db.session.add(AuditLog(
        action='SETUP',
        detail=f'Created ballot for {participant_count} participants, {tv_count} TV slips, {no_tv_count} no-TV slips.'
    ))
    db.session.commit()
    flash('Ballot created. Share each participant’s private link, then start Round 1.', 'success')
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/start-round-1', methods=['POST'])
@admin_required
def start_round1():
    s = state()
    if Participant.query.count() == 0:
        flash('Create the participant ballot first.', 'error')
        return redirect(url_for('admin_dashboard'))
    if s.current_round != 0:
        flash('Round 1 can only be started from setup mode.', 'error')
        return redirect(url_for('admin_dashboard'))
    s.current_round = 1
    db.session.add(AuditLog(action='ROUND1_START', detail='Round 1 opened.'))
    db.session.commit()
    flash('Round 1 is now open.', 'success')
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/start-round-2', methods=['POST'])
@admin_required
def start_round2():
    s = state()
    if s.current_round != 1 or not all_round1_done():
        flash('Round 2 can start only after all participants complete Round 1.', 'error')
        return redirect(url_for('admin_dashboard'))
    s.current_round = 2
    db.session.add(AuditLog(action='ROUND2_START', detail='Round 2 opened in Round-1 number order.'))
    db.session.commit()
    flash('Round 2 is now open. Number 1 draws first.', 'success')
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/reset', methods=['POST'])
@admin_required
def reset_ballot():
    BallotCard.query.delete()
    Participant.query.delete()
    AuditLog.query.delete()
    s = state()
    s.current_round = 0
    db.session.commit()
    flash('Ballot reset.', 'success')
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/audit')
@admin_required
def audit():
    logs = AuditLog.query.order_by(AuditLog.id.asc()).all()
    return render_template('audit.html', logs=logs)


@app.route('/p/<code>')
def participant_page(code):
    p = Participant.query.filter_by(access_code=code.upper()).first_or_404()
    s = state()
    cards = []
    current = None

    if s.current_round == 1 and p.order_number is None:
        cards = BallotCard.query.filter_by(round_no=1).order_by(BallotCard.position.asc()).all()
    elif s.current_round == 2 and p.result_type is None:
        current = current_round2_participant()
        if current and current.id == p.id:
            cards = BallotCard.query.filter_by(round_no=2).order_by(BallotCard.position.asc()).all()
    elif s.current_round == 2:
        current = current_round2_participant()

    participant_count = Participant.query.count()
    return render_template(
        'participant.html',
        participant=p,
        state=s,
        cards=cards,
        current=current,
        participant_count=participant_count,
        tv_count=min(len(TV_SERIALS), participant_count),
        no_tv_count=max(0, participant_count - len(TV_SERIALS)),
    )


@app.route('/p/<code>/draw/1/<int:position>', methods=['POST'])
def draw_round1(code, position):
    card_count = BallotCard.query.filter_by(round_no=1).count()
    if not 1 <= position <= card_count:
        abort(400)
    s = state()
    if s.current_round != 1:
        flash('Round 1 is not open.', 'error')
        return redirect(url_for('participant_page', code=code))

    try:
        p = db.session.query(Participant).filter_by(access_code=code.upper()).with_for_update().first()
        if not p:
            abort(404)
        if p.order_number is not None:
            flash('You have already drawn your Round 1 number.', 'error')
            return redirect(url_for('participant_page', code=code))

        card = db.session.query(BallotCard).filter_by(round_no=1, position=position).with_for_update().first()
        if not card or card.claimed_by is not None:
            db.session.rollback()
            flash('That card was just taken. Choose another available card.', 'error')
            return redirect(url_for('participant_page', code=code))

        p.order_number = int(card.payload)
        p.round1_card = position
        p.round1_at = datetime.now(timezone.utc)
        card.claimed_by = p.id
        db.session.add(AuditLog(action='ROUND1_DRAW', detail=f'{p.name} drew order number {p.order_number} from card position {position}.'))
        db.session.commit()
        flash(f'Your Round 1 number is {p.order_number}.', 'success')
    except Exception:
        db.session.rollback()
        raise
    return redirect(url_for('participant_page', code=code))


@app.route('/p/<code>/draw/2/<int:position>', methods=['POST'])
def draw_round2(code, position):
    card_count = BallotCard.query.filter_by(round_no=2).count()
    if not 1 <= position <= card_count:
        abort(400)
    s = state()
    if s.current_round != 2:
        flash('Round 2 is not open.', 'error')
        return redirect(url_for('participant_page', code=code))

    try:
        p = db.session.query(Participant).filter_by(access_code=code.upper()).with_for_update().first()
        if not p:
            abort(404)
        if p.result_type is not None:
            flash('You have already completed Round 2.', 'error')
            return redirect(url_for('participant_page', code=code))

        current = db.session.query(Participant).filter(
            Participant.order_number.isnot(None), Participant.result_type.is_(None)
        ).order_by(Participant.order_number.asc()).with_for_update().first()
        if not current or current.id != p.id:
            db.session.rollback()
            flash('It is not your turn yet.', 'error')
            return redirect(url_for('participant_page', code=code))

        card = db.session.query(BallotCard).filter_by(round_no=2, position=position).with_for_update().first()
        if not card or card.claimed_by is not None:
            db.session.rollback()
            flash('That card was just taken. Choose another available card.', 'error')
            return redirect(url_for('participant_page', code=code))

        payload = json.loads(card.payload)
        p.round2_card = position
        p.round2_at = datetime.now(timezone.utc)
        p.result_type = payload['type']
        p.tv_serial = payload.get('serial')
        card.claimed_by = p.id
        result_text = f'TV serial {p.tv_serial}' if p.result_type == 'TV' else 'NO TV'
        db.session.add(AuditLog(action='ROUND2_DRAW', detail=f'Order #{p.order_number} {p.name} drew {result_text} from card position {position}.'))

        # Flush so all_round2_done can see this pending assignment in the session.
        db.session.flush()
        if Participant.query.filter(Participant.result_type.is_(None)).count() == 0:
            s.current_round = 3
            db.session.add(AuditLog(action='COMPLETE', detail='All Round 2 draws completed.'))
        db.session.commit()
        flash('Your Round 2 draw is complete.', 'success')
    except Exception:
        db.session.rollback()
        raise
    return redirect(url_for('participant_page', code=code))


@app.route('/status')
def public_status():
    s = state()
    participants = Participant.query.order_by(Participant.order_number.is_(None), Participant.order_number.asc(), Participant.id.asc()).all()
    current = current_round2_participant() if s.current_round == 2 else None
    return render_template('status.html', state=s, participants=participants, current=current)


with app.app_context():
    db.create_all()
    state()


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=int(os.getenv('PORT', '5000')), debug=os.getenv('FLASK_DEBUG') == '1')
