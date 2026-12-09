import os, time, threading, requests
from flask import Flask
from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ApplicationBuilder, CommandHandler, CallbackQueryHandler, MessageHandler, filters

BOT_TOKEN = os.environ.get("BOT_TOKEN")
BSCSCAN_API_KEY = os.environ.get("BSCSCAN_API_KEY")
OWNER_WALLET = "0xb5a477aF106c5268BfF0772C39F07E8C5C29d678"

app_flask = Flask(__name__)
@app_flask.route('/')
def home(): return "Spark Tap Bot is online!"
def run_flask(): app_flask.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))

users = {}
tasks = []
pending_ads = {}
used_txids = set()
PACKAGES = {100:1, 200:2, 300:3, 400:4, 500:5, 600:6, 700:7, 800:8, 900:9, 1000:10}

def get_user(uid):
    if uid not in users:
        users[uid] = {"coins":0, "power":250, "last_refill":time.time(), "withdrawn_total":0, "has_deposited":False, "taps":0}
    return users[uid]

def refill(u):
    now = time.time()
    speed = 30 if (not u["has_deposited"] and u["withdrawn_total"] >= 2) else 10
    gained = int((now - u["last_refill"]) // speed)
    if gained > 0:
        u["power"] = min(250, u["power"] + gained)
        u["last_refill"] = now
    return u["power"]

def main_menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🟡 Tap to Earn", callback_data="tap")],
        [InlineKeyboardButton("📋 Tasks", callback_data="tasks"), InlineKeyboardButton("📢 Advertise", callback_data="advertise")],
        [InlineKeyboardButton("👛 Wallet", callback_data="wallet"), InlineKeyboardButton("👥 Referral", callback_data="referral")],
        [InlineKeyboardButton("ℹ️ About", callback_data="about")]
    ])

async def start(update, context):
    get_user(update.effective_user.id)
    await update.message.reply_text("Welcome to *Spark Tap Bot* 🟡\n\nTap to earn Spark Coins.\n100,000 Coins = $1\nYou start with 250 Power FREE.\n\nYou can withdraw up to $2 FREE without deposit.", parse_mode="Markdown", reply_markup=main_menu())

async def tap_page(update, context):
    q = update.callback_query; u = get_user(q.from_user.id); refill(u); await q.answer()
    await q.edit_message_text(f"🟡 *Tap Page*\n\nCoins: {u['coins']} ({u['coins']/100000:.4f}$)\nPower: {u['power']}/250\nTaps: {u['taps']}\n\n1 tap = 0.5 Coins, 1 Power.", parse_mode="Markdown", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🟡 TAP +0.5", callback_data="do_tap")],[InlineKeyboardButton("⬅️ Back", callback_data="home")]]))

async def do_tap(update, context):
    q = update.callback_query; u = get_user(q.from_user.id); refill(u)
    if u["power"] <= 0:
        await q.answer("No Power! Wait for refill.", show_alert=True); return
    u["power"] -= 1; u["coins"] += 0.5; u["taps"] += 1
    await q.answer(f"+0.5 Coins! Power left: {u['power']}")
    await tap_page(update, context)

async def tasks_page(update, context):
    q = update.callback_query; await q.answer()
    live = [t for t in tasks if t["status"]=="live"]
    text = "📋 *Tasks*\n\nEvery task = 500 Coins ($0.005).\n\n"
    buttons = []
    if not live: text += "No live tasks yet. Check Advertise to add yours."
    for t in live:
        text += f"• {t['title']} — {t['done_count']}/{t['target']} done — Reward 500 Coins\n"
        buttons.append([InlineKeyboardButton(f"Do: {t['button']}", url=t["link"]), InlineKeyboardButton("Claim 500", callback_data=f"claim_{t['id']}")])
    buttons.append([InlineKeyboardButton("⬅️ Back", callback_data="home")])
    await q.edit_message_text(text, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(buttons))

async def claim_task(update, context):
    q = update.callback_query; u = get_user(q.from_user.id)
    tid = int(q.data.split("_")[1]); t = next((x for x in tasks if x["id"]==tid), None)
    if not t or t["status"]!="live":
        await q.answer("Task not live", show_alert=True); return
    if q.from_user.id in t.get("claimed_by", []):
        await q.answer("You already claimed!", show_alert=True); return
    t.setdefault("claimed_by", []).append(q.from_user.id); t["done_count"]+=1; u["coins"]+=500
    if t["done_count"]>=t["target"]: t["status"]="done"
    await q.answer("✅ +500 Coins!"); await tasks_page(update, context)

async def advertise_page(update, context):
    q = update.callback_query; await q.answer()
    text = "📢 *Advertise - $1 = 100 users*\n\nRate FIXED. You cannot choose price.\n100=$1, 200=$2, 300=$3, 400=$4, 500=$5, 600=$6, 700=$7, 800=$8, 900=$9, 1000=$10\n\nTask will NOT go live until you pay. No bypass. Auto-verify in 1-3 mins.\n\nChoose package:"
    buttons = [[InlineKeyboardButton(f"{k} users = ${v}", callback_data=f"ad_pkg_{k}")] for k,v in PACKAGES.items()]
    buttons.append([InlineKeyboardButton("⬅️ Back", callback_data="home")])
    await q.edit_message_text(text, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(buttons))

async def ad_pkg(update, context):
    q = update.callback_query; uid = q.from_user.id
    target = int(q.data.split("_")[2]); pending_ads[uid]={"target":target,"price":PACKAGES[target],"step":"title"}
    await q.answer(); await q.edit_message_text(f"You chose {target} users = ${PACKAGES[target]}.\n\nNow send your Task TITLE:", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Cancel", callback_data="home")]]))

def verify_payment(txid, expected):
    try:
        url = f"https://api.bscscan.com/api?module=account&action=tokentx&address={OWNER_WALLET}&startblock=0&endblock=99999999&sort=desc&apikey={BSCSCAN_API_KEY}"
        r = requests.get(url, timeout=15).json()
        if r.get("status")!="1": return False
        for tx in r.get("result", []):
            if tx["hash"].lower()==txid.lower():
                amount = int(tx["value"]) / (10**int(tx["tokenDecimal"]))
                if tx["to"].lower()==OWNER_WALLET.lower() and amount >= expected - 0.01: return True
        return False
    except: return False

async def handle_text(update, context):
    uid = update.effective_user.id
    if uid not in pending_ads: return
    ad = pending_ads[uid]; txt = update.message.text.strip()
    if ad["step"]=="title":
        ad["title"]=txt; ad["step"]="link"; await update.message.reply_text("Now send your LINK:")
    elif ad["step"]=="link":
        ad["link"]=txt; ad["step"]="button"; await update.message.reply_text("Now send BUTTON TEXT:")
    elif ad["step"]=="button":
        ad["button"]=txt; ad["step"]="pay"
        await update.message.reply_text(f"✅ Saved.\nTitle: {ad['title']}\n\nNow PAY ${ad['price']} USDT BEP20 to:\n`{OWNER_WALLET}`\n\nAfter paying, send your TxID here.", parse_mode="Markdown")
    elif ad["step"]=="pay":
        if txt in used_txids:
            await update.message.reply_text("❌ TxID already used. NOT live."); return
        if verify_payment(txt, ad["price"]):
            used_txids.add(txt); nid=len(tasks)+1
            tasks.append({"id":nid,"title":ad["title"],"link":ad["link"],"button":ad["button"],"target":ad["target"],"done_count":0,"status":"live","claimed_by":[]})
            del pending_ads[uid]
            await update.message.reply_text(f"✅ Payment verified! Task now LIVE for {ad['target']} users.", reply_markup=main_menu())
        else:
            await update.message.reply_text("⏳ Not verified yet. Wait 1-3 mins and send TxID again. Task PENDING, NOT live.", reply_markup=main_menu())

async def wallet_page(update, context):
    q = update.callback_query; u = get_user(q.from_user.id); await q.answer()
    await q.edit_message_text(f"👛 *Wallet*\n\nCoins: {u['coins']} = ${u['coins']/100000:.4f}\nWithdrawn free: ${u['withdrawn_total']}\n\nDeposit: USDT BEP20 ONLY, Min $1\nAddress: `{OWNER_WALLET}`\n\nWithdraw: Min 1000 Coins ($0.01), 1/day.\nSmall $0.01-$0.99 instant 5% fee.\nLarge $1+ manual 24h 10% fee.\nFree limit: $2 total without deposit.", parse_mode="Markdown", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back", callback_data="home")]]))

async def referral_page(update, context):
    q = update.callback_query; await q.answer()
    bot_username = (await context.bot.get_me()).username
    link = f"https://t.me/{bot_username}?start={q.from_user.id}"
    await q.edit_message_text(f"👥 *Referral*\n\nYour link:\n{link}\n\nReward: 20 Power + 5 Coins after friend taps 10 Coins.", parse_mode="Markdown", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back", callback_data="home")]]))

async def about_page(update, context):
    q = update.callback_query; await q.answer()
    await q.edit_message_text("ℹ️ *About - 100% Transparent*\n\nYou can withdraw up to $2 total for FREE without deposit.\n\n• Tapping: 1 tap = 0.5 Coins, 1 Power, Max 250, Start 250 Power\n• Refill: 10s before $2, 30s after $2 for free users\n• Deposit: USDT BEP20 only, Min $1, NOT investment\n• Withdraw: Min $0.01, 1/day, Small instant 5%, Large 24h 10%\n• Tasks: 500 Coins fixed, target 100/1000\n• Advertise: $1 = 100 users, must pay before live, auto-verify 1-3 mins", parse_mode="Markdown", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back", callback_data="home")]]))

async def home(update, context):
    q = update.callback_query; await q.answer(); await q.edit_message_text("Welcome back to *Spark Tap Bot* 🟡\nChoose:", parse_mode="Markdown", reply_markup=main_menu())

async def router(update, context):
    q = update.callback_query
    if q.data=="tap": await tap_page(update, context)
    elif q.data=="do_tap": await do_tap(update, context)
    elif q.data=="tasks": await tasks_page(update, context)
    elif q.data.startswith("claim_"): await claim_task(update, context)
    elif q.data=="advertise": await advertise_page(update, context)
    elif q.data.startswith("ad_pkg_"): await ad_pkg(update, context)
    elif q.data=="wallet": await wallet_page(update, context)
    elif q.data=="referral": await referral_page(update, context)
    elif q.data=="about": await about_page(update, context)
    elif q.data=="home": await home(update, context)

if __name__=="__main__":
    threading.Thread(target=run_flask, daemon=True).start()
    app = ApplicationBuilder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(router))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    print("Spark Tap Bot running...")
    app.run_polling()
