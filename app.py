import os
import re
from slack_bolt import App
from slack_bolt.adapter.flask import SlackRequestHandler
from flask import Flask, request
from notion_client import Client
from datetime import datetime

# 初期化
app = App(
    token=os.environ["SLACK_BOT_TOKEN"],
    signing_secret=os.environ["SLACK_SIGNING_SECRET"]
)
notion = Client(auth=os.environ["NOTION_API_KEY"])
flask_app = Flask(__name__)
handler = SlackRequestHandler(app)

# DB ID
KINTAI_DB_ID = os.environ["KINTAI_DB_ID"]
KOSU_DB_ID = os.environ["KOSU_DB_ID"]
MEMBER_DB_ID = os.environ["MEMBER_DB_ID"]
PROJECT_DB_ID = os.environ["PROJECT_DB_ID"]

# SlackユーザーIDからNotionメンバーIDを取得
def get_notion_member_id(slack_user_id):
    results = notion.databases.query(
        database_id=MEMBER_DB_ID,
        filter={"property": "SlackユーザーID", "rich_text": {"equals": slack_user_id}}
    )
    if results["results"]:
        return results["results"][0]["id"]
    return None

# プロジェクト名からNotionプロジェクトIDを取得
def get_notion_project_id(project_name):
    results = notion.databases.query(
        database_id=PROJECT_DB_ID,
        filter={"property": "プロジェクト名", "title": {"contains": project_name}}
    )
    if results["results"]:
        return results["results"][0]["id"]
    return None

# /出勤 コマンド
@app.command("/出勤")
def handle_shukkin(ack, body, client):
    ack()
    slack_user_id = body["user_id"]
    user_name = body["user_name"]
    now = datetime.now().isoformat()

    member_id = get_notion_member_id(slack_user_id)
    if not member_id:
        client.chat_postMessage(
            channel=body["channel_id"],
            text=f"<@{slack_user_id}> メンバーマスタに登録されていません。管理者に連絡してください。"
        )
        return

    notion.pages.create(
        parent={"database_id": KINTAI_DB_ID},
        properties={
            "名前": {"title": [{"text": {"content": f"{user_name}_{datetime.now().strftime('%Y-%m-%d')}"}}]},
            "メンバー": {"relation": [{"id": member_id}]},
            "出勤時刻": {"date": {"start": now}},
        }
    )
    client.chat_postMessage(
        channel=body["channel_id"],
        text=f"✅ <@{slack_user_id}> 出勤を記録しました（{datetime.now().strftime('%H:%M')}）"
    )

# /退勤 コマンド
@app.command("/退勤")
def handle_taikin(ack, body, client):
    ack()
    slack_user_id = body["user_id"]
    user_name = body["user_name"]
    now = datetime.now().isoformat()

    member_id = get_notion_member_id(slack_user_id)
    if not member_id:
        client.chat_postMessage(
            channel=body["channel_id"],
            text=f"<@{slack_user_id}> メンバーマスタに登録されていません。管理者に連絡してください。"
        )
        return

    # 本日の出勤レコードを検索
    today = datetime.now().strftime("%Y-%m-%d")
    results = notion.databases.query(
        database_id=KINTAI_DB_ID,
        filter={
            "and": [
                {"property": "メンバー", "relation": {"contains": member_id}},
                {"property": "出勤時刻", "date": {"on_or_after": f"{today}T00:00:00"}}
            ]
        }
    )

    if not results["results"]:
        client.chat_postMessage(
            channel=body["channel_id"],
            text=f"<@{slack_user_id}> 本日の出勤記録が見つかりません。先に /出勤 を入力してください。"
        )
        return

    page_id = results["results"][0]["id"]
    notion.pages.update(
        page_id=page_id,
        properties={
            "退勤時刻": {"date": {"start": now}}
        }
    )
    client.chat_postMessage(
        channel=body["channel_id"],
        text=f"✅ <@{slack_user_id}> 退勤を記録しました（{datetime.now().strftime('%H:%M')}）お疲れ様でした！"
    )

# /工数 コマンド（使い方：/工数 PJ名 作業内容 時間h）
@app.command("/工数")
def handle_kosu(ack, body, client):
    ack()
    slack_user_id = body["user_id"]
    text = body.get("text", "").strip()

    # 入力パース（例：AAプロジェクト 設計書作成 2.5h）
    match = re.match(r"(.+?)\s+(.+?)\s+([\d.]+)h?$", text)
    if not match:
        client.chat_postMessage(
            channel=body["channel_id"],
            text=f"<@{slack_user_id}> 入力形式が正しくありません。\n使い方：`/工数 プロジェクト名 作業内容 時間h`\n例：`/工数 AAプロジェクト 設計書作成 2.5h`"
        )
        return

    project_name, task_name, hours = match.group(1), match.group(2), float(match.group(3))
    now = datetime.now().isoformat()

    member_id = get_notion_member_id(slack_user_id)
    project_id = get_notion_project_id(project_name)

    if not member_id:
        client.chat_postMessage(channel=body["channel_id"], text=f"<@{slack_user_id}> メンバーマスタに登録されていません。")
        return
    if not project_id:
        client.chat_postMessage(channel=body["channel_id"], text=f"<@{slack_user_id}> プロジェクト「{project_name}」が見つかりません。プロジェクトマスタを確認してください。")
        return

    end_time = datetime.now()
    start_time = datetime.fromtimestamp(end_time.timestamp() - hours * 3600)

    notion.pages.create(
        parent={"database_id": KOSU_DB_ID},
        properties={
            "名前": {"title": [{"text": {"content": f"{body['user_name']}_{datetime.now().strftime('%Y-%m-%d')}_{task_name}"}}]},
            "メンバー": {"relation": [{"id": member_id}]},
            "プロジェクト": {"relation": [{"id": project_id}]},
            "作業内容": {"rich_text": [{"text": {"content": task_name}}]},
            "開始時刻": {"date": {"start": start_time.isoformat()}},
            "終了時刻": {"date": {"start": end_time.isoformat()}},
        }
    )
    client.chat_postMessage(
        channel=body["channel_id"],
        text=f"✅ <@{slack_user_id}> 工数を記録しました\nPJ：{project_name} ／ 作業：{task_name} ／ {hours}時間"
    )

# Flask ルーティング
@flask_app.route("/slack/events", methods=["POST"])
def slack_events():
    return handler.handle(request)

@flask_app.route("/", methods=["GET"])
def health_check():
    return "OK", 200

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 3000))
    flask_app.run(host="0.0.0.0", port=port)
