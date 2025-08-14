import os
from flask import Flask, render_template, jsonify, request
from flask_mail import Mail, Message
import pandas as pd
import json

app = Flask(__name__)

# --- メール設定 (Renderの環境変数から読み込むように修正) ---
app.config['MAIL_SERVER'] = 'smtp.gmail.com'
app.config['MAIL_PORT'] = 587
app.config['MAIL_USE_TLS'] = True
app.config['MAIL_USERNAME'] = os.environ.get('MAIL_USERNAME')
app.config['MAIL_PASSWORD'] = os.environ.get('MAIL_PASSWORD')
app.config['MAIL_DEFAULT_SENDER'] = os.environ.get('MAIL_USERNAME')

mail = Mail(app)
# ----------------------------------------------------

# --- データ管理 ---
# 本番環境ではデータベース推奨ですが、このプロトタイプでは変数で管理します。
lessons = []
transfer_requests = []
request_counter = 1

# --- 初期データ読み込み ---
def load_initial_data():
    """
    提供されたCSVファイルを読み込み、カレンダー表示用のデータ形式に変換します。
    """
    try:
        # ヘッダーが3行目から始まることを指定して読み込み
        df = pd.read_csv('時間割.xlsx - Sheet1.csv', header=2)
        # 最初の列を曜日に見立てて前後の値で埋める
        df.iloc[:, 0] = df.iloc[:, 0].ffill()
        df = df.dropna(subset=[df.columns[0]])
        df = df.rename(columns={df.columns[0]: '曜日', df.columns[1]: '講師'})

        # カレンダーイベントリストを作成
        events = []
        # 日付は仮で設定（例：今週）
        from datetime import date, timedelta
        today = date.today()
        start_of_week = today - timedelta(days=today.weekday()) # 週の始まり（月曜日）

        day_map = {'月': 0, '火': 1, '水': 2, '木': 3, '金': 4, '土': 5, '日': 6}
        time_map = {
            '1限': {'start': '15:00', 'end': '16:20'},
            '2限': {'start': '16:30', 'end': '17:50'},
            '3限': {'start': '18:00', 'end': '19:20'},
            '4限': {'start': '19:30', 'end': '20:50'},
        }

        for index, row in df.iterrows():
            day_of_week_str = row['曜日'][:1] # "月曜日" -> "月"
            if day_of_week_str not in day_map:
                continue

            current_date = start_of_week + timedelta(days=day_map[day_of_week_str])

            for time_slot, content in row.items():
                if time_slot in time_map and pd.notna(content):
                    # "科目\n生徒名" の形式を分割
                    parts = str(content).split('\n')
                    title = parts[0] if len(parts) > 0 else '情報なし'
                    student_name = parts[1] if len(parts) > 1 else '情報なし'
                    
                    event = {
                        'id': f"lesson-{index}-{time_slot}",
                        'title': f"{title} ({student_name})",
                        'start': f"{current_date.strftime('%Y-%m-%d')}T{time_map[time_slot]['start']}",
                        'end': f"{current_date.strftime('%Y-%m-%d')}T{time_map[time_slot]['end']}",
                        'extendedProps': {
                            'teacher': row['講師'],
                            'subject': title,
                            'student': student_name,
                            'grade': '（学年情報）' # CSVにないので仮設定
                        },
                        'backgroundColor': '#3788d8',
                        'borderColor': '#3788d8'
                    }
                    events.append(event)
        return events
    except FileNotFoundError:
        print("時間割.xlsx - Sheet1.csv ファイルが見つかりません。ルートディレクトリに配置してください。")
        return []

# アプリケーション起動時にデータを読み込む
lessons = load_initial_data()

# --- ルーティング（URLと関数の紐付け） ---

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/admin')
def admin():
    sorted_requests = sorted(transfer_requests, key=lambda r: r['id'], reverse=True)
    return render_template('admin.html', requests=sorted_requests)

@app.route('/api/lessons')
def get_lessons():
    return jsonify(lessons)

@app.route('/api/request_transfer', methods=['POST'])
def request_transfer():
    global request_counter
    data = request.json
    
    new_request = {
        'id': request_counter,
        'student_name': data['student_name'],
        'student_email': data['student_email'],
        'original_event_id': data['original_event']['id'],
        'original_event_title': data['original_event']['title'],
        'original_event_start': data['original_event']['start'],
        'new_start': data['new_start'],
        'new_end': data['new_end'],
        'comment': data['comment'],
        'status': 'pending'
    }
    transfer_requests.append(new_request)
    request_counter += 1
    
    print("新しい振替リクエスト:", new_request)
    return jsonify({'status': 'success', 'message': '振替リクエストを送信しました。承認されるまでお待ちください。'})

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

    target_request['status'] = new_status
    print(f"リクエスト {req_id} を {new_status} に更新しました。")

    if new_status == 'approved':
        # カレンダーのイベント情報を更新
        for lesson in lessons:
            if lesson['id'] == target_request['original_event_id']:
                lesson['start'] = target_request['new_start']
                lesson['end'] = target_request['new_end']
                print(f"カレンダーのコマを更新しました: {lesson['id']}")
                break
        
        # 保護者に承認メールを送信
        try:
            msg = Message(
                subject="【塾】コマ振替承認のお知らせ",
                recipients=[target_request['student_email']]
            )
            msg.html = render_template(
                'email_approved.html', 
                request=target_request
            )
            mail.send(msg)
            print(f"承認メールを送信しました: {target_request['student_email']}")
        except Exception as e:
            print(f"メール送信に失敗しました: {e}")
            return jsonify({'status': 'success_with_mail_error', 'message': 'ステータスは更新しましたが、メール送信に失敗しました。'})

    return jsonify({'status': 'success', 'message': 'ステータスを更新しました。'})

# Gunicornから実行されるためのエントリーポイント
if __name__ == '__main__':
    app.run()