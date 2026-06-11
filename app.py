import os
from datetime import datetime

from flask import (
    Flask, render_template, redirect, url_for,
    request, flash
)
from flask_sqlalchemy import SQLAlchemy
from flask_login import (
    LoginManager, UserMixin, login_user,
    login_required, logout_user, current_user
)
from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

app = Flask(__name__)
app.config['SECRET_KEY'] = 'super-tajny-klucz-zmien-mnie'
app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get("postgresql://rodzinne_zaklady_db_user:BPsC27cdYgcbNx67hgKDi2rbbpLQBce7@dpg-d8lc668jo6nc73d5gllg-a/rodzinne_zaklady_db")
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = 'login'


# MODELE
class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(64), unique=True, nullable=False)
    password_hash = db.Column(db.String(128), nullable=False)
    is_admin = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    bets = db.relationship('Bet', backref='user', lazy=True)

    def set_password(self, password: str):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    def total_points(self) -> int:
        return sum(b.points or 0 for b in self.bets)


class Match(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    home_team = db.Column(db.String(64), nullable=False)
    away_team = db.Column(db.String(64), nullable=False)
    start_time = db.Column(db.DateTime, nullable=False)
    home_score = db.Column(db.Integer, nullable=True)
    away_score = db.Column(db.Integer, nullable=True)

    bets = db.relationship('Bet', backref='match', lazy=True)

    @property
    def is_started(self) -> bool:
        return datetime.utcnow() >= self.start_time

    @property
    def is_finished(self) -> bool:
        return self.home_score is not None and self.away_score is not None


class Bet(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    match_id = db.Column(db.Integer, db.ForeignKey('match.id'), nullable=False)
    pred_home = db.Column(db.Integer, nullable=False)
    pred_away = db.Column(db.Integer, nullable=False)
    points = db.Column(db.Integer, nullable=True)  # liczone po zakończeniu meczu

    __table_args__ = (
        db.UniqueConstraint('user_id', 'match_id', name='unique_user_match_bet'),
    )


@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))


# POMOCNICZE
def ensure_db():
    with app.app_context():
        db.create_all()


def calculate_points(real_home, real_away, pred_home, pred_away) -> int:
    # 3 pkt – dokładny wynik
    # 1 pkt – poprawny zwycięzca/remis
    # 0 pkt – inaczej
    if real_home == pred_home and real_away == pred_away:
        return 3

    real_diff = real_home - real_away
    pred_diff = pred_home - pred_away

    real_sign = (real_diff > 0) - (real_diff < 0)
    pred_sign = (pred_diff > 0) - (pred_diff < 0)

    if real_sign == pred_sign:
        return 1
    return 0


def require_admin():
    if not current_user.is_authenticated or not current_user.is_admin:
        flash("Brak uprawnień administratora.", "danger")
        return False
    return True


# ROUTES
@app.route('/')
@login_required
def index():
    return render_template('index.html')


@app.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('index'))

    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '').strip()

        if not username or not password:
            flash("Podaj login i hasło.", "warning")
            return redirect(url_for('register'))

        if User.query.filter_by(username=username).first():
            flash("Taki użytkownik już istnieje.", "danger")
            return redirect(url_for('register'))

        user = User(username=username)
        user.set_password(password)

        # pierwszy użytkownik w bazie zostaje adminem
        if User.query.count() == 0:
            user.is_admin = True

        db.session.add(user)
        db.session.commit()
        flash("Konto utworzone, możesz się zalogować.", "success")
        return redirect(url_for('login'))

    return render_template('register.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('index'))

    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '').strip()

        user = User.query.filter_by(username=username).first()
        if user and user.check_password(password):
            login_user(user)
            flash("Zalogowano.", "success")
            return redirect(url_for('index'))
        else:
            flash("Błędny login lub hasło.", "danger")

    return render_template('login.html')


@app.route('/logout')
@login_required
def logout():
    logout_user()
    flash("Wylogowano.", "info")
    return redirect(url_for('login'))


@app.route('/profile', methods=['GET', 'POST'])
@login_required
def profile():
    if request.method == 'POST':
        old = request.form.get('old_password', '')
        new = request.form.get('new_password', '')

        if not current_user.check_password(old):
            flash("Stare hasło nieprawidłowe.", "danger")
        elif not new:
            flash("Nowe hasło nie może być puste.", "warning")
        else:
            current_user.set_password(new)
            db.session.commit()
            flash("Hasło zmienione.", "success")

    return render_template('profile.html', user=current_user)


@app.route('/matches')
@login_required
def matches():
    all_matches = Match.query.order_by(Match.start_time.asc()).all()
    user_bets = {b.match_id: b for b in current_user.bets}
    return render_template('matches.html', matches=all_matches, user_bets=user_bets)


@app.route('/match/<int:match_id>/bet', methods=['GET', 'POST'])
@login_required
def match_bet(match_id):

    match = Match.query.get_or_404(match_id)

    if match.is_finished:
        flash("Nie można edytować typu po zakończeniu meczu.", "danger")
        return redirect(url_for('matches'))

    if datetime.utcnow() >= match.start_time:
        flash("Nie można obstawiać po rozpoczęciu meczu.", "warning")
        return redirect(url_for('matches'))

    if match.is_started:
        flash("Nie można obstawiać po rozpoczęciu meczu.", "warning")
        return redirect(url_for('matches'))

    bet = Bet.query.filter_by(user_id=current_user.id, match_id=match.id).first()

    if request.method == 'POST':
        try:
            pred_home = int(request.form.get('pred_home'))
            pred_away = int(request.form.get('pred_away'))
        except (TypeError, ValueError):
            flash("Podaj poprawne liczby goli.", "danger")
            return redirect(url_for('match_bet', match_id=match.id))

        if bet is None:
            bet = Bet(
                user_id=current_user.id,
                match_id=match.id,
                pred_home=pred_home,
                pred_away=pred_away
            )
            db.session.add(bet)
        else:
            bet.pred_home = pred_home
            bet.pred_away = pred_away

        db.session.commit()
        flash("Typ zapisany.", "success")
        return redirect(url_for('matches'))

    return render_template('match_bet.html', match=match, bet=bet)


@app.route('/ranking')
@login_required
def ranking():
    users = User.query.all()
    ranking_list = sorted(users, key=lambda u: u.total_points(), reverse=True)
    return render_template('ranking.html', ranking=ranking_list)


# ADMIN – zarządzanie użytkownikami
@app.route('/admin/users', methods=['GET', 'POST'])
@login_required
def admin_users():
    if not require_admin():
        return redirect(url_for('index'))

    if request.method == 'POST':
        action = request.form.get('action')
        user_id = request.form.get('user_id')
        user = User.query.get(int(user_id)) if user_id else None

        if not user:
            flash("Użytkownik nie istnieje.", "danger")
        else:
            if action == 'toggle_admin':
                if user.id == current_user.id and user.is_admin:
                    flash("Nie możesz odebrać sobie samemu admina.", "warning")
                else:
                    user.is_admin = not user.is_admin
                    db.session.commit()
                    flash("Zmieniono uprawnienia.", "success")
            elif action == 'delete':
                if user.id == current_user.id:
                    flash("Nie możesz usunąć samego siebie.", "warning")
                else:
                    db.session.delete(user)
                    db.session.commit()
                    flash("Użytkownik usunięty.", "info")

    users = User.query.order_by(User.created_at.asc()).all()
    return render_template('admin_users.html', users=users)


# ADMIN – mecze
@app.route('/admin/matches', methods=['GET', 'POST'])
@login_required
def admin_matches():
    if not require_admin():
        return redirect(url_for('index'))

    if request.method == 'POST':
        form_type = request.form.get('form_type')

        if form_type == 'create':
            home_team = request.form.get('home_team', '').strip()
            away_team = request.form.get('away_team', '').strip()
            start_str = request.form.get('start_time', '').strip()

            if not home_team or not away_team or not start_str:
                flash("Uzupełnij wszystkie pola.", "warning")
            else:
                try:
                    # format: YYYY-MM-DD HH:MM
                    start_time = datetime.strptime(start_str, '%Y-%m-%d %H:%M')
                except ValueError:
                    flash("Zły format daty. Użyj: RRRR-MM-DD GG:MM", "danger")
                else:
                    m = Match(
                        home_team=home_team,
                        away_team=away_team,
                        start_time=start_time
                    )
                    db.session.add(m)
                    db.session.commit()
                    flash("Mecz dodany.", "success")

        elif form_type == 'result':
            match_id = int(request.form.get('match_id'))
            match = Match.query.get(match_id)
            if not match:
                flash("Mecz nie istnieje.", "danger")
            else:
                try:
                    home_score = int(request.form.get('home_score'))
                    away_score = int(request.form.get('away_score'))
                except (TypeError, ValueError):
                    flash("Podaj poprawne wyniki.", "danger")
                else:
                    match.home_score = home_score
                    match.away_score = away_score

                    # przelicz punkty dla wszystkich typów
                    for bet in match.bets:
                        bet.points = calculate_points(
                            match.home_score,
                            match.away_score,
                            bet.pred_home,
                            bet.pred_away
                        )
                    db.session.commit()
                    flash("Wynik zapisany i punkty przeliczone.", "success")

    matches = Match.query.order_by(Match.start_time.desc()).all()
    return render_template('admin_matches.html', matches=matches)


if __name__ == '__main__':
    ensure_db()
    app.run(debug=True)
