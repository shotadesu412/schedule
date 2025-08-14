from flask import Flask, render_template, jsonify, request
from flask_mail import Mail, Message # Flask-Mailをインポート
import pandas as pd
import json

app = Flask(__name__)

# --- メール設定 (Gmailの例) ---
# ご自身の情報に書き換えてください
app.config['MAIL_SERVER'] = 'smtp.gmail.com'
app.config['MAIL_PORT'] = 587
app.config['MAIL_USE_TLS'] = True
app.config['MAIL_USERNAME'] = 'YOUR_GMAIL_ADDRESS@gmail.com'  # ★ご自身のGmailアドレス
app.config['MAIL_PASSWORD'] = 'YOUR_APP_PASSWORD'          # ★Gmailのアプリパスワード
app.config['MAIL_DEFAULT_SENDER'] = 'YOUR_GMAIL_ADDRESS@gmail.com' # ★ご自身のGmailアドレス

mail = Mail(app)
# -----------------------------

# --- データ管理 ---
lessons = []
transfer_requests = []
request_counter = 1

# --- 初期データ読み込み (変更なし) ---
def load_initial_data():
    try:
        df = pd.read_csv('時間割.xlsx - Sheet1.csv', header=2)
        df.iloc[:, 0] = df.iloc[:, 0].ffill()
        df = df.dropna(subset=[df.columns[0]])
        df = df.rename(columns={df.columns[0]: '曜日', df.columns[1]: '講師'})
        events = []
        from datetime import date, timedelta
        today = date.today()
        start_of_week = today - timedelta(days=today.weekday())
        day_map = {'月': 0, '火': 1, '水': 2, '木': 3, '金': 4, '土': 5, '日': 6}
        time_map = {
            '1限': {'start': '15:00', 'end': '16:20'},
            '2限': {'start': '16:30', 'end': '17:50'},
            '3限': {'start': '18:00', 'end': '19:20'},
            '4限': {'start': '19:30', 'end': '20:50'},
        }
        for index, row in df.iterrows():
            day_of_week_str = row['曜日'][:1]
            if day_of_week_str not in day_map: continue
            current_date = start_of_week + timedelta(days=day_map[day_of_week_str])
            for time_slot, content in row.items():
                if time_slot in time_map and pd.notna(content):
                    parts = str(content).split('\n')
                    title = parts[0] if len(parts) > 0 else '情報なし'
                    student_name = parts[1] if len(parts) > 1 else '情報なし'
                    event = {
                        'id': f"lesson-{index}-{time_slot}",
                        'title': f"{title} ({student_name})",
                        'start': f"{current_date.strftime('%Y-%m-%d')}T{time_map[time_slot]['start']}",
                        'end': f"{current_date.strftime('%Y-%m-%d')}T{time_map[time_slot]['end']}",
                        'extendedProps': {
                            'teacher': row['講師'], 'subject': title,
                            'student': student_name, 'grade': '（学年情報）'
                        },
                        'backgroundColor': '#3788d8', 'borderColor': '#3788d8'
                    }
                    events.append(event)
        return events
    except FileNotFoundError:
        print("CSVファイルが見つかりません。")
        return []

lessons = load_initial_data()

# --- ルーティング ---

# 1. 生徒・保護者向けページ (変更なし)
@app.route('/')
def index():
    return render_template('index.html')

# 2. 管理者向けページ (変更なし)
@app.route('/admin')
def admin():
    # リクエストをIDの降順（新しいものが上）にソートして渡す
    sorted_requests = sorted(transfer_requests, key=lambda r: r['id'], reverse=True)
    return render_template('admin.html', requests=sorted_requests)

# 3. カレンダーに表示するレッスン情報を返すAPI (変更なし)
@app.route('/api/lessons')
def get_lessons():
    return jsonify(lessons)

# 4. 振替リクエストを受け付けるAPI (機能追加)
@app.route('/api/request_transfer', methods=['POST'])
def request_transfer():
    global request_counter
    data = request.json
    
    new_request = {
        'id': request_counter,
        'student_name': data['student_name'],
        'student_email': data['student_email'], # メールアドレスを追加
        'original_event_id': data['original_event']['id'], # 元のイベントIDを追加
        'original_event_title': data['original_event']['title'],
        'original_event_start': data['original_event']['start'],
        'new_start': data['new_start'],
        'new_end': data['new_end'], # 新しい終了時間を追加
        'comment': data['comment'],
        'status': 'pending'
    }
    transfer_requests.append(new_request)
    request_counter += 1
    
    print("新しい振替リクエスト:", new_request)
    return jsonify({'status': 'success', 'message': '振替リクエストを送信しました。承認されるまでお待ちください。'})

# 5. 管理者がリクエスト一覧を取得するAPI (変更なし)
@app.route('/api/admin/requests')
def get_admin_requests():
    return jsonify(transfer_requests)

# 6. リクエストを承認/却下するAPI (機能追加)
@app.route('/api/admin/update_request_status', methods=['POST'])
def update_request_status():
    data = request.json
    req_id = data['request_id']
    new_status = data['status']
    
    target_request = None
    for req in transfer_requests:
        if req['id'] == req_id:
            target_request = req
            break

    if not target_request:
        return jsonify({'status': 'error', 'message': 'Request not found'}), 404

    # ステータスを更新
    target_request['status'] = new_status
    print(f"リクエスト {req_id} を {new_status} に更新しました。")

    # --- ★承認された場合の処理 ---
    if new_status == 'approved':
        # 1. カレンダーのイベント情報を更新
        for lesson in lessons:
            if lesson['id'] == target_request['original_event_id']:
                lesson['start'] = target_request['new_start']
                lesson['end'] = target_request['new_end']
                print(f"カレンダーのコマを更新しました: {lesson['id']}")
                break
        
        # 2. 保護者に承認メールを送信
        try:
            msg = Message(
                subject="【塾】コマ振替承認のお知らせ",
                recipients=[target_request['student_email']] # 送信先
            )
            # メール本文をHTMLで作成
            msg.html = render_template(
                'email_approved.html', 
                request=target_request
            )
            mail.send(msg)
            print(f"承認メールを送信しました: {target_request['student_email']}")
        except Exception as e:
            print(f"メール送信に失敗しました: {e}")
            # メール送信が失敗しても処理は継続するが、エラーメッセージを返す
            return jsonify({'status': 'success_with_mail_error', 'message': 'ステータスは更新しましたが、メール送信に失敗しました。'})

    return jsonify({'status': 'success', 'message': 'ステータスを更新しました。'})


if __name__ == '__main__':
    app.run(debug=True)