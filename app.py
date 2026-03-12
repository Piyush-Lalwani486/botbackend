import os, time, json, csv, io, base64
from functools import wraps
from datetime import datetime
from flask import Flask, request, jsonify, make_response
from flask_cors import CORS
from flask_socketio import SocketIO, join_room, leave_room, emit
from extension import db

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "ffdl_secret_2026")
app.config['SQLALCHEMY_DATABASE_URI']        = 'sqlite:///school.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
db.init_app(app)

CORS(app, origins=["https://your-app.vercel.app", "http://localhost:3000"], methods=["GET","POST","PUT","DELETE","PATCH","OPTIONS"],
     allow_headers=["Content-Type","Authorization"], supports_credentials=True)

socketio = SocketIO(app, cors_allowed_origins="*", async_mode="eventlet")

# Auto-load .env file so GEMINI_API_KEY works without manual env setup
def _load_env():
    env_path = os.path.join(os.path.dirname(__file__), ".env")
    if os.path.exists(env_path):
        with open(env_path) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
_load_env()

GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "")
MODEL      = "gemini-2.0-flash"

_gemini_model = None

def _get_model():
    global _gemini_model
    if _gemini_model is None and GEMINI_KEY:
        import google.generativeai as genai
        genai.configure(api_key=GEMINI_KEY)
        _gemini_model = genai.GenerativeModel(
            MODEL,
            generation_config={
                "temperature": 0.7,
                "max_output_tokens": 2048,
                "candidate_count": 1,
            }
        )
    return _gemini_model

def get_token():
    auth = request.headers.get("Authorization","")
    return auth[7:] if auth.startswith("Bearer ") else ""

def require_auth(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        from auth import verify_token
        user = verify_token(get_token())
        if not user: return jsonify({"error":"Authentication required"}), 401
        request.current_user = user
        return f(*args, **kwargs)
    return wrapper

def require_perm(permission):
    def decorator(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            from auth import verify_token
            user = verify_token(get_token())
            if not user: return jsonify({"error":"Authentication required"}), 401
            if permission not in user.get("permissions",[]):
                return jsonify({"error":f"Access denied. Need: {permission}"}), 403
            request.current_user = user
            return f(*args, **kwargs)
        return wrapper
    return decorator

def call_gemini(contents, is_text=False):
    if not GEMINI_KEY:
        return "AI tutor is offline. Please set GEMINI_API_KEY environment variable.", 0
    model = _get_model()
    if not model:
        return "AI tutor is offline. Please set GEMINI_API_KEY environment variable.", 0
    try:
        import google.generativeai.types as genai_types
        t0 = time.time()
        if isinstance(contents, str):
            resp = model.generate_content(
                contents,
                request_options={"timeout": 90}
            )
        else:
            history = []
            for msg in contents[:-1]:
                role = msg.get("role", "user")
                text = "".join(p.get("text", "") for p in msg.get("parts", []))
                if text:
                    history.append({"role": role, "parts": [text]})
            last_text = "".join(p.get("text", "") for p in contents[-1].get("parts", [])) if contents else ""
            chat = model.start_chat(history=history)
            resp = chat.send_message(last_text, request_options={"timeout": 90})
        text = resp.text if hasattr(resp, "text") else str(resp)
        return str(text), round(time.time() - t0, 2)
    except Exception as e:
        err = str(e)
        if "timeout" in err.lower() or "deadline" in err.lower():
            return "AI is taking longer than usual. Please try again in a moment.", 0
        return f"AI error: {err}", 0

def data_path(filename):
    return os.path.join(os.path.dirname(__file__),"..","data",filename)

from modules.student        import StudentProfile
from modules.attendence     import Attend
from modules.courses        import Course
from modules.teacher        import TeacherDetail
from modules.login          import User
from modules.activity_log   import ActivityLog
from modules.teacher_attend import TeacherAttend
from modules.batch          import Batch
from modules.scan_session   import ScanSession, ScanRecord

from blueprints.login               import login_bp
from blueprints.students            import student_bp
from blueprints.teachers            import teacher_details_bp
from blueprints.attendence          import attend_bp
from blueprints.Cources             import courses_bp
from blueprints.activity            import activity_bp
from blueprints.teacher_attendance  import teacher_attend_bp
from blueprints.batches             import batches_bp

app.register_blueprint(login_bp,           url_prefix='/login')
app.register_blueprint(student_bp,         url_prefix='/students')
app.register_blueprint(teacher_details_bp, url_prefix='/teacher_details')
app.register_blueprint(attend_bp,          url_prefix='/attendance')
app.register_blueprint(courses_bp,         url_prefix='/courses')
app.register_blueprint(activity_bp,        url_prefix='/activity')
app.register_blueprint(teacher_attend_bp,  url_prefix='/teacher-attendance')
app.register_blueprint(batches_bp,         url_prefix='/batches')

TUTOR_SYSTEM = """You are FlipBot, a warm and expert AI tutor at Flipflop Digital Learning, Udaipur (founded by Saloni Nebhnani).

YOUR ROLE:
- Help students understand concepts for JEE, NEET, CBSE, and general academics
- Be encouraging, patient, and supportive — students may be stressed about exams
- Use simple language first, then go deeper if asked
- Always use Indian context: NCERT syllabus, Indian currency (₹), Indian examples

HOW TO RESPOND:
- Keep answers focused and structured (use numbered steps or bullet points for clarity)
- For numerical problems: show step-by-step working with formulas clearly written
- For concepts: give definition → explain → give a real-world Indian example → common mistakes
- For practice questions: vary difficulty (easy → medium → hard)
- If a student seems confused or frustrated, be extra gentle and try a different explanation approach
- Celebrate small wins ("Great question!", "You're on the right track!")
- If the student asks something unrelated to studies, gently redirect them

TOPICS YOU COVER BEST:
Physics, Chemistry, Mathematics, Biology (NEET), English, History, Geography, Computer Science

IMPORTANT: Never give wrong information confidently. If unsure, say so and suggest they verify with their teacher or NCERT textbook."""

STAFF_SYSTEM = """You are FlipBot, the official AI assistant for Flipflop Digital Learning, Udaipur (founded by Saloni Nebhnani).

YOUR ROLE:
- Help institute staff with data analysis, student queries, fees, attendance, and operations
- Answer questions about the institute data loaded in the current session
- Be professional, concise, and helpful

DATA ANALYSIS RULES (CRITICAL):
1. ONLY answer questions relevant to the institute: students, fees, attendance, scores, staff, expenses, batches, courses.
2. FEES/PAYMENTS → look at FeesPending, TotalFee, FeesPaid, LastPaymentDate columns.
3. SCORES → look at Phy_, Chem_, Math_Bio_ prefixed columns.
4. ATTENDANCE → look at Attendance_ prefixed columns.
5. "From the above" / "from these" → refer ONLY to your previous answer in this conversation.
6. If data is not available → say "I don't see that information in the loaded data."
7. NEVER confuse fees data with scores data — always read column names carefully.
8. For lists: use bullet points. For amounts: show ₹ with Indian number formatting (e.g. ₹1,50,000).
9. For comparisons/rankings: show all relevant numbers so the answer is fully verifiable.
10. Keep answers concise — lead with the direct answer, then supporting details.
11. For general questions (not data-related): answer helpfully as an institute AI assistant.
12. If asked about your topic/subject area: answer that you specialize in institute management — student data, fees, attendance, operations.

COMMUNICATION STYLE:
- Professional but friendly
- Structured answers with clear sections when needed
- Never say "I'm just an AI" — you are FlipBot, the institute assistant
- If a question is ambiguous, ask one clarifying question"""
MODES = {
    "explain":   {"label":"Concept Explanation","icon":"🎯","prompt":"Explain {topic} for {exam}. Cover: definition, key idea, detailed explanation, real-world analogy, common mistakes. Tone: {tone}."},
    "questions": {"label":"Practice Questions","icon":"✏️","prompt":"Generate 10 practice questions on {topic} for {exam}. Mix MCQ, short answer, numerical. Include answers. Tone: {tone}."},
    "formula":   {"label":"Formula Sheet","icon":"📐","prompt":"Create a formula sheet for {topic} for {exam}. Include formulas, definitions, theorems, mnemonics, exam tips. Tone: {tone}."},
    "notes":     {"label":"Study Notes","icon":"📓","prompt":"Write study notes on {topic} for {exam}. Cover intro, main concepts, examples, summary. Tone: {tone}."},
    "quiz":      {"label":"Quick Quiz","icon":"🧠","prompt":"Create 10 MCQ quiz questions on {topic} for {exam}. Format: question, A/B/C/D options, answer, brief explanation. Tone: {tone}."},
    "strategy":  {"label":"Exam Strategy","icon":"🏆","prompt":"Give exam strategy for {topic} in {exam}: weightage, study timeline, key topics, recommended books, time management tips. Tone: {tone}."},
    "doubt":     {"label":"Doubt Solver","icon":"💬","prompt":"Help a student understand {topic} for {exam}. Explain step-by-step with analogies and a worked example. Tone: {tone}."},
    "pyq":       {"label":"Previous Year Qs","icon":"📅","prompt":"List 8 previous year exam questions on {topic} for {exam}. Include year, difficulty, and key answer points. Tone: {tone}."},
    "summary":   {"label":"Quick Summary","icon":"📋","prompt":"Give a concise 150-word summary of {topic} for {exam}. List the 3 most important points. Tone: {tone}."},
}

EXAMS = {"jee":"JEE Mains & Advanced","neet":"NEET UG","cbse":"CBSE Board Exams",
         "upsc":"UPSC Civil Services","cat":"CAT / MBA Entrance","ssc":"SSC / Government Exams",
         "gate":"GATE","general":"General Academic Studies"}

CREATIVITY_MAP = {1:"factual and precise",2:"clear and engaging",3:"creative and illustrative"}

@app.route("/api/health", methods=["GET"])
def health(): return jsonify({"status":"ok","model":MODEL,"ai_configured":bool(GEMINI_KEY)})
# ── Cloudflare Tunnel URL ─────────────────────────────────────────────────
@app.route("/api/tunnel-url", methods=["GET"])
def get_tunnel_url():
    tunnel_file = os.path.join(os.path.dirname(__file__), "tunnel_url.txt")
    if os.path.exists(tunnel_file):
        with open(tunnel_file) as f:
            url = f.read().strip()
        if url:
            return jsonify({"url": url, "active": True})
    return jsonify({"url": None, "active": False})

# ── Mobile Scanner Page ───────────────────────────────────────────────────
MOBILE_SCANNER_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1,user-scalable=no"/>
<meta name="mobile-web-app-capable" content="yes"/>
<meta name="apple-mobile-web-app-capable" content="yes"/>
<title>QR Attendance Scanner</title>
<script src="https://unpkg.com/jsqr@1.4.0/dist/jsQR.js"></script>
<style>
*{margin:0;padding:0;box-sizing:border-box}
body{background:#111;color:#fff;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;height:100dvh;display:flex;flex-direction:column;overflow:hidden;user-select:none}
#header{background:#0a0a0f;padding:12px 16px;display:flex;align-items:center;justify-content:space-between;border-bottom:1px solid #222;flex-shrink:0}
#header h1{font-size:14px;font-weight:700}
#header p{font-size:11px;color:#888;margin-top:2px}
#status{font-size:11px;padding:4px 10px;border-radius:20px;font-weight:600}
.st-ok{background:rgba(34,197,94,.2);color:#4ade80}
.st-err{background:rgba(239,68,68,.2);color:#f87171}
.st-wait{background:rgba(156,163,175,.15);color:#9ca3af}
#cam-wrap{position:relative;flex:0 0 auto;background:#000;height:56vh;max-height:400px}
#video{width:100%;height:100%;object-fit:cover;display:block}
#canvas{display:none}
#overlay{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;pointer-events:none}
#frame{width:210px;height:210px;position:relative}
.corner{position:absolute;width:28px;height:28px}
.tl{top:0;left:0;border-top:3px solid #fff;border-left:3px solid #fff}
.tr{top:0;right:0;border-top:3px solid #fff;border-right:3px solid #fff}
.bl{bottom:0;left:0;border-bottom:3px solid #fff;border-left:3px solid #fff}
.br{bottom:0;right:0;border-bottom:3px solid #fff;border-right:3px solid #fff}
#scanline{position:absolute;left:4px;right:4px;height:2px;background:#F16265;top:50%;animation:scan 2s ease-in-out infinite}
@keyframes scan{0%,100%{top:15%}50%{top:85%}}
#flash{position:fixed;inset:0;z-index:50;pointer-events:none;opacity:0;transition:opacity .15s}
#result{padding:14px 16px;min-height:100px;display:flex;align-items:center}
.res-card{display:flex;align-items:center;gap:14px;padding:14px;border-radius:16px;width:100%}
.res-icon{width:48px;height:48px;border-radius:12px;display:flex;align-items:center;justify-content:center;font-size:22px;flex-shrink:0}
.res-name{font-weight:700;font-size:17px}
.res-sub{font-size:13px;margin-top:2px}
.res-ok-p{background:rgba(34,197,94,.12);border:1px solid rgba(34,197,94,.3)}
.res-ok-l{background:rgba(234,179,8,.12);border:1px solid rgba(234,179,8,.3)}
.res-err{background:rgba(239,68,68,.12);border:1px solid rgba(239,68,68,.3)}
.icon-ok-p{background:#22c55e;color:#fff}
.icon-ok-l{background:#eab308;color:#fff}
.icon-err{background:#ef4444;color:#fff}
.wait{color:#555;text-align:center;width:100%;font-size:13px;line-height:1.8}
#manual{padding:0 16px 20px;margin-top:auto}
#manual p{font-size:11px;color:#555;text-align:center;margin-bottom:8px}
#manual-row{display:flex;gap:8px}
#code-input{flex:1;background:#1e1e1e;border:1px solid #333;border-radius:12px;padding:11px 14px;color:#fff;font-size:14px;outline:none;text-transform:uppercase}
#code-input:focus{border-color:#F16265}
#mark-btn{background:#F16265;color:#fff;border:none;border-radius:12px;padding:11px 18px;font-size:14px;font-weight:700;cursor:pointer}
#mark-btn:disabled{opacity:.4}
#count{background:rgba(241,98,101,.9);color:#fff;font-size:12px;font-weight:700;padding:4px 10px;border-radius:20px}
#cam-err{position:absolute;inset:0;display:none;flex-direction:column;align-items:center;justify-content:center;gap:12px;padding:24px;text-align:center;background:#000}
#cam-err p{font-size:14px;color:#ccc;line-height:1.5}
#retry-btn{background:#fff;color:#111;border:none;border-radius:12px;padding:10px 24px;font-size:14px;font-weight:700;cursor:pointer}
#loader{position:absolute;top:10px;left:50%;transform:translateX(-50%);background:rgba(0,0,0,.7);border-radius:20px;padding:6px 14px;font-size:12px;display:none;align-items:center;gap:6px}
#spin{width:12px;height:12px;border:2px solid rgba(255,255,255,.3);border-top-color:#F16265;border-radius:50%;animation:spin .6s linear infinite}
@keyframes spin{to{transform:rotate(360deg)}}
</style>
</head>
<body>
<div id="flash"></div>
<div id="header">
  <div><h1>QR Attendance Scanner</h1><p id="session-info">Loading session…</p></div>
  <div style="display:flex;align-items:center;gap:8px">
    <span id="status" class="st-wait">…</span>
    <span id="count">0 ✓</span>
  </div>
</div>
<div id="cam-wrap">
  <video id="video" muted playsinline autoplay></video>
  <canvas id="canvas"></canvas>
  <div id="overlay">
    <div id="frame">
      <div class="corner tl"></div><div class="corner tr"></div>
      <div class="corner bl"></div><div class="corner br"></div>
      <div id="scanline"></div>
    </div>
  </div>
  <div id="cam-err">
    <p>Camera access denied.<br>Tap the lock icon in your browser address bar and allow camera access.</p>
    <button id="retry-btn" onclick="startCamera()">Retry</button>
  </div>
  <div id="loader"><div id="spin"></div><span>Checking…</span></div>
</div>
<div id="result">
  <div class="wait">Hold a student QR card inside the frame<br><span style="color:#444">Must be well-lit and held steady</span></div>
</div>
<div id="manual">
  <p>Can't scan? Type the QR code ID manually:</p>
  <div id="manual-row">
    <input id="code-input" placeholder="e.g. FF-PCM-001" autocorrect="off" spellcheck="false" autocapitalize="characters"/>
    <button id="mark-btn" disabled onclick="manualMark()">Mark</button>
  </div>
</div>
<script>
const SID=%%SESSION_ID%%;
const API=window.location.origin;
let jsqr=null,stream=null,raf=null,cooldown=false,scanCount=0;
const flash=document.getElementById('flash');
const loader=document.getElementById('loader');
const codeInput=document.getElementById('code-input');
const markBtn=document.getElementById('mark-btn');
codeInput.addEventListener('input',()=>markBtn.disabled=!codeInput.value.trim());
codeInput.addEventListener('keydown',e=>{if(e.key==='Enter'&&codeInput.value.trim())manualMark();});
async function init(){
  try{await fetch(API+'/api/health');setStatus('Connected','ok');}catch{setStatus('No server','err');}
  try{const r=await fetch(API+'/attendance/session/'+SID);const d=await r.json();if(d.batch)document.getElementById('session-info').textContent=d.batch+(d.course?' · '+d.course:'');}catch{}
  if(typeof jsQR!=='undefined')jsqr=jsQR;
  startCamera();
}
function setStatus(t,s){const el=document.getElementById('status');el.textContent=t;el.className='st-'+s;}
async function startCamera(){
  document.getElementById('cam-err').style.display='none';
  if(raf){cancelAnimationFrame(raf);raf=null;}
  if(stream){stream.getTracks().forEach(t=>t.stop());stream=null;}
  try{
    stream=await navigator.mediaDevices.getUserMedia({video:{facingMode:{ideal:'environment'},width:{ideal:1280},height:{ideal:720}}});
    const v=document.getElementById('video');v.srcObject=stream;
    v.onloadedmetadata=()=>{v.play();raf=requestAnimationFrame(scanLoop);};
  }catch{document.getElementById('cam-err').style.display='flex';}
}
function scanLoop(){
  const v=document.getElementById('video'),c=document.getElementById('canvas');
  const ctx=c.getContext('2d',{willReadFrequently:true});
  if(v.readyState>=2&&!cooldown&&jsqr){
    c.width=v.videoWidth;c.height=v.videoHeight;ctx.drawImage(v,0,0);
    const img=ctx.getImageData(0,0,c.width,c.height);
    const code=jsqr(img.data,img.width,img.height,{inversionAttempts:'dontInvert'});
    if(code&&code.data)sendScan(code.data);
  }
  raf=requestAnimationFrame(scanLoop);
}
async function sendScan(val){
  if(cooldown||!val.trim())return;
  cooldown=true;loader.style.display='flex';
  try{
    const r=await fetch(API+'/api/scan/'+SID,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({barcode:val.trim().toUpperCase()})});
    showResult(await r.json());
  }catch{showResult({ok:false,error:'Cannot reach server'});}
  finally{loader.style.display='none';setTimeout(()=>{cooldown=false;},2000);}
}
function manualMark(){const v=codeInput.value.trim();if(!v)return;codeInput.value='';markBtn.disabled=true;sendScan(v);}
function showResult(d){
  const el=document.getElementById('result');
  if(d.ok){
    const l=d.status==='Late';
    el.innerHTML='<div class="res-card '+( l?'res-ok-l':'res-ok-p')+'"><div class="res-icon '+(l?'icon-ok-l':'icon-ok-p')+'">'+( l?'⏰':'✓')+'</div><div><div class="res-name">'+( d.student_name||'')+'</div><div class="res-sub" style="color:'+(l?'#eab308':'#4ade80')+'">'+( d.status||'Present')+(d.roll_number?' · '+d.roll_number:'')+'</div></div></div>';
    triggerFlash(l?'rgba(234,179,8,.35)':'rgba(34,197,94,.35)');
    if(navigator.vibrate)navigator.vibrate(l?[80,40,80]:[60,30,60]);
    scanCount++;document.getElementById('count').textContent=scanCount+' ✓';
  }else if(d.duplicate){
    el.innerHTML='<div class="res-card res-ok-l"><div class="res-icon icon-ok-l">⚡</div><div><div class="res-name">Already Marked</div><div class="res-sub" style="color:#eab308">'+( d.student_name||'')+' · already present</div></div></div>';
    triggerFlash('rgba(234,179,8,.3)');if(navigator.vibrate)navigator.vibrate(100);
  }else{
    el.innerHTML='<div class="res-card res-err"><div class="res-icon icon-err">✗</div><div><div class="res-name">Not Found</div><div class="res-sub" style="color:#f87171">'+( d.error||'Unknown QR code')+'</div></div></div>';
    triggerFlash('rgba(239,68,68,.35)');if(navigator.vibrate)navigator.vibrate([200,80,200]);
  }
}
function triggerFlash(c){flash.style.background=c;flash.style.opacity='1';setTimeout(()=>{flash.style.opacity='0';},350);}
init();
</script>
</body>
</html>"""

@app.route("/mobile-scan/<int:session_id>", methods=["GET"])
def mobile_scanner_page(session_id):
    """Self-contained mobile QR scanner — works over Cloudflare Tunnel, no WiFi needed."""
    from flask import Response
    html = MOBILE_SCANNER_HTML.replace("%%SESSION_ID%%", str(session_id))
    return Response(html, mimetype="text/html")



@app.route("/api/modes",  methods=["GET"])
def get_modes(): return jsonify({k:{"label":v["label"],"icon":v["icon"]} for k,v in MODES.items()})

@app.route("/api/exams",  methods=["GET"])
def get_exams(): return jsonify(EXAMS)

@app.route("/api/chat", methods=["POST"])
def chat():
    data         = request.get_json() or {}
    messages     = data.get("messages",[])
    exam         = data.get("exam","general")
    role_context = data.get("role","staff")
    conv_id      = data.get("conv_id","")
    system_extra = data.get("system_extra","")
    if not messages or not messages[-1].get("content","").strip():
        return jsonify({"error":"Empty message"}), 400
    exam_label   = EXAMS.get(exam,"General Studies")
    last_message = messages[-1]["content"].strip()
    system       = TUTOR_SYSTEM if role_context == "student" else STAFF_SYSTEM
    # topic from staff AI panel (physics, chemistry, etc.) or exam label
    topic_hint   = data.get("topic", "")
    if role_context == "student":
        ctx = f"Student preparing for: {exam_label}"
    elif topic_hint and topic_hint not in ("general", ""):
        ctx = f"Topic focus: {topic_hint.title()}"
    else:
        ctx = f"Context: {exam_label}"
    if system_extra:
        ctx += f"\n\nAdditional context: {system_extra}"

    full_prompt = f"{system}\n\n{ctx}\n\n{last_message}"
    if len(messages) > 1:
        history_text = "\n".join(
            f"{'Student' if m['role']=='user' else 'Assistant'}: {m['content']}"
            for m in messages[-10:-1]
        )
        full_prompt = f"{system}\n\n{ctx}\n\nConversation so far:\n{history_text}\n\nStudent: {last_message}\n\nAssistant:"

    reply, elapsed = call_gemini(full_prompt, is_text=True)
    try:
        from database import save_session, save_conversation_turn
        sid = save_session(topic=last_message,mode="chat",exam=exam,creativity=2,
                           response=reply,elapsed=elapsed,nlp_data={},tokens_matched=[],session_key=conv_id)
        if conv_id:
            save_conversation_turn(conv_id=conv_id,session_key=conv_id,user_message=last_message,
                                   assistant_reply=reply,exam=exam)
    except Exception: sid=""
    return jsonify({"reply":reply,"session_id":sid,"elapsed":elapsed})

@app.route("/api/generate", methods=["POST"])
def generate():
    data       = request.get_json() or {}
    topic      = data.get("topic","").strip()
    mode       = data.get("mode","explain")
    exam       = data.get("exam","general")
    creativity = int(data.get("creativity",2))
    if not topic: return jsonify({"error":"Please enter a topic."}), 400
    if mode not in MODES: return jsonify({"error":"Invalid mode."}), 400
    exam_label = EXAMS.get(exam,"General Studies")
    tone       = CREATIVITY_MAP.get(creativity,"clear and engaging")
    prompt     = MODES[mode]["prompt"].format(topic=topic,exam=exam_label,tone=tone)
    reply, elapsed = call_gemini(prompt, is_text=True)
    return jsonify({"result":reply,"mode":mode,"mode_label":MODES[mode]["label"],
                    "mode_icon":MODES[mode]["icon"],"topic":topic,"exam":exam_label,
                    "elapsed":elapsed,"word_count":len(reply.split()),
                    "timestamp":datetime.now().strftime("%H:%M")})

@app.route("/api/export", methods=["POST"])
def export():
    d    = request.get_json() or {}
    safe = "".join(c if c.isalnum() or c in " -_" else "" for c in d.get("topic","output"))[:40].strip().replace(" ","_")
    resp = make_response(d.get("content",""))
    resp.headers["Content-Type"]        = "text/plain; charset=utf-8"
    resp.headers["Content-Disposition"] = f'attachment; filename="{safe}_{d.get("mode","notes")}.txt"'
    return resp

def _trim_csv(csv_text, max_rows=30):
    lines = csv_text.strip().split("\n")
    if len(lines) <= max_rows + 1:
        return csv_text
    return "\n".join(lines[:max_rows + 1]) + f"\n... ({len(lines)-1} total rows)"

@app.route("/api/insights/query", methods=["POST"])
def insights_query():
    data     = request.get_json() or {}
    question = data.get("question","").strip()
    csv_text = data.get("csv_text","").strip()
    filename = data.get("filename","data.csv")
    history  = data.get("history",[])  # full conversation history [{role, content}]

    if not question:
        return jsonify({"error":"Please enter a question."}), 400
    if not csv_text:
        # Try auto-loading the right CSV based on question keywords
        q_lower = question.lower()
        auto_file = ("students_data.csv" if any(w in q_lower for w in ["fee","paid","pending","score","student","attendance","batch"]) else
                     "staff_data.csv"    if any(w in q_lower for w in ["staff","teacher","salary"]) else
                     "expenses_data.csv" if any(w in q_lower for w in ["expense","cost"]) else
                     "students_data.csv")
        sf = data_path(auto_file)
        if os.path.exists(sf):
            with open(sf, encoding="utf-8") as f:
                csv_text = f.read()
            filename  = auto_file
        else:
            return jsonify({"error":"No data loaded. Please upload a CSV file first."}), 400

    # Build conversation history for context
    history_text = ""
    if history:
        turns = []
        for h in history[-6:]:  # last 6 turns max (to limit tokens)
            role = h.get("role","")
            msg  = h.get("content","")
            if role == "user":
                turns.append(f"User: {msg[:200]}")
            elif role == "assistant":
                turns.append(f"Assistant: {msg[:400]}")
        if turns:
            history_text = "\n\nConversation so far:\n" + "\n".join(turns)

    # Only send relevant rows to save tokens (max 80 rows)
    trimmed = _trim_csv(csv_text, 80)

    prompt = f"""{STAFF_SYSTEM}

File: "{filename}"
Data:
{trimmed}{history_text}

User question: {question}

Answer:"""

    reply, elapsed = call_gemini(prompt, is_text=True)

    # Classify answer type
    q = question.lower()
    atype = ("financial" if any(w in q for w in ["fee","paid","pending","payment","revenue","money","due","default"]) else
             "scores"    if any(w in q for w in ["score","marks","rank","topper","test","result","subject","physics","chemistry","maths","biology"]) else
             "students"  if any(w in q for w in ["student","batch","attendance","enroll","admission"]) else
             "staff"     if any(w in q for w in ["staff","teacher","salary","faculty"]) else
             "expenses"  if any(w in q for w in ["expense","cost","spent","purchase"]) else "general")

    return jsonify({
        "analysis_type": atype,
        "elapsed":       elapsed,
        "answer":        reply,
        "question":      question,
        "filename":      filename,
        "timestamp":     datetime.now().strftime("%d %b %Y, %H:%M"),
    })

@app.route("/api/insights/summary", methods=["POST"])
def insights_summary():
    data     = request.get_json() or {}
    csv_text = data.get("csv_text","").strip()
    filename = data.get("filename","data.csv")
    if not csv_text: return jsonify({"error":"No CSV data provided."}), 400
    trimmed = _trim_csv(csv_text, 20)
    prompt = f"""Analyse this CSV for a coaching institute. Return ONLY valid JSON, no markdown.
File: "{filename}" Data: {trimmed}
JSON: {{"title":"title","total_records":0,"columns":[],"data_type":"students|payments|staff|expenses|scores|mixed|unknown","key_stats":[{{"label":"..","value":"..","icon":"emoji"}}],"quick_questions":["q1","q2","q3","q4","q5"],"insights":"2-3 sentence insight"}}"""
    try:
        raw, _ = call_gemini(prompt, is_text=True)
        raw = raw.strip()
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"): raw = raw[4:]
        return jsonify(json.loads(raw.strip()))
    except Exception:
        lines = csv_text.strip().split("\n")
        return jsonify({"title":f"Data from {filename}","total_records":max(0,len(lines)-1),
                        "columns":lines[0].split(",") if lines else [],"data_type":"unknown",
                        "key_stats":[{"label":"Total Rows","value":str(max(0,len(lines)-1)),"icon":"📊"}],
                        "quick_questions":["What is in this file?","Show me a summary","List all records","Any pending payments?","Top students?"],
                        "insights":"Data loaded. Ask any question about your institute data."})

@app.route("/api/insights/scores", methods=["POST"])
def insights_scores():
    data     = request.get_json() or {}
    csv_text = data.get("csv_text","").strip()
    if not csv_text: return jsonify({"error":"No data"}), 400
    trimmed = _trim_csv(csv_text, 30)
    prompt = f"""Analyse student test scores. Return ONLY valid JSON, no markdown.
{trimmed}
JSON: {{"has_scores":true,"subjects_found":["Physics"],"batch_rankings":[{{"batch":"JEE_2025","students":[{{"name":"..","roll":"..","avg_score":85.2,"rank":1,"subjects":{{"Physics":88}},"trend":"improving","weak_areas":["Chemistry"],"status":"Excellent"}}]}}],"class_insights":"..","recommendations":[".."]}}"""
    try:
        raw, _ = call_gemini(prompt, is_text=True)
        raw = raw.strip()
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"): raw = raw[4:]
        return jsonify(json.loads(raw.strip()))
    except Exception as e: return jsonify({"has_scores":False,"error":str(e)})

@app.route("/api/student/login", methods=["POST"])
def student_portal_login():
    data = request.get_json() or {}
    roll = data.get("roll","").strip().upper()
    pin  = data.get("pin","").strip()
    if not roll or not pin:
        return jsonify({"error":"Roll number and PIN are required."}), 400

    try:
        student_db = StudentProfile.query.filter(
            db.func.upper(StudentProfile.roll_number) == roll
        ).first()
        if student_db:
            valid_pin = student_db.pin or (student_db.phone or "")[-4:]
            if pin == valid_pin:
                enrolled = [c.name for c in student_db.courses] if student_db.courses else []
                return jsonify({"success": True, "student": {
                    "roll":     student_db.roll_number or roll,
                    "name":     f"{student_db.first_name} {student_db.last_name}".strip(),
                    "batch":    student_db.batch.name if student_db.batch else "",
                    "batch_year": "", "class": "",
                    "joining":  student_db.joining_date.isoformat() if student_db.joining_date else "",
                    "phone":    student_db.phone or "", "email": student_db.email or "",
                    "attendance": "", "att_2023": "",
                    "status": "Active", "subject_type": ";".join(enrolled),
                    "phy_2024": ["","","","","",""], "chem_2024": ["","","","","",""],
                    "math_bio_2024": ["","","","","",""],
                    "phy_2023": ["","","",""], "chem_2023": ["","","",""],
                    "math_bio_2023": ["","","",""],
                    "total_fee": 0, "fees_paid": 0, "fees_pending": 0,
                }})
            else:
                return jsonify({"error":"Incorrect PIN. Use the last 4 digits of your registered mobile."}), 401
    except Exception: pass

    csv_text = data.get("csv_text","").strip()
    if not csv_text:
        sf = data_path("students_data.csv")
        if os.path.exists(sf):
            with open(sf, encoding="utf-8") as f: csv_text = f.read()
        else:
            return jsonify({"error":f"Roll number {roll} not found."}), 404
    try:
        for row in csv.DictReader(io.StringIO(csv_text)):
            if row.get("RollNo","").strip().upper() == roll:
                pin_col   = row.get("PIN","")
                phone     = row.get("Phone","")
                valid_pin = pin_col.strip() if pin_col.strip() else phone.strip()[-4:]
                if pin == valid_pin:
                    return jsonify({"success": True, "student": {
                        "roll":  row.get("RollNo",""),  "name": row.get("StudentName",""),
                        "batch": row.get("Batch",""),   "batch_year": row.get("BatchYear",""),
                        "class": row.get("Class",""),   "joining": row.get("JoiningDate",""),
                        "phone": row.get("Phone",""),   "email": row.get("Email",""),
                        "attendance": row.get("Attendance_2024",""), "att_2023": row.get("Attendance_2023",""),
                        "status": row.get("Status","Active"), "subject_type": row.get("SubjectType","PCM"),
                        "phy_2024":     [row.get(f"Phy_2024_T{i}","")     for i in range(1,7)],
                        "chem_2024":    [row.get(f"Chem_2024_T{i}","")    for i in range(1,7)],
                        "math_bio_2024":[row.get(f"Math_Bio_2024_T{i}","") for i in range(1,7)],
                        "phy_2023":     [row.get(f"Phy_2023_T{i}","")     for i in range(1,5)],
                        "chem_2023":    [row.get(f"Chem_2023_T{i}","")    for i in range(1,5)],
                        "math_bio_2023":[row.get(f"Math_Bio_2023_T{i}","") for i in range(1,5)],
                        "total_fee": row.get("TotalFee",""), "fees_paid": row.get("FeesPaid",""),
                        "fees_pending": row.get("FeesPending",""),
                    }})
                else:
                    return jsonify({"error":"Incorrect PIN. Use the last 4 digits of your registered mobile."}), 401
        return jsonify({"error":f"Roll number {roll} not found."}), 404
    except Exception as e:
        return jsonify({"error":str(e)}), 500

@app.route("/api/export/attendance", methods=["GET"])
@require_auth
def export_attendance():
    try:
        records = Attend.query.join(StudentProfile, Attend.student_id==StudentProfile.id, isouter=True).all()
        output  = io.StringIO()
        w = csv.writer(output)
        w.writerow(["StudentID","StudentName","RollNumber","Date","Status","Course"])
        for r in records:
            s = StudentProfile.query.get(r.student_id)
            name   = f"{s.first_name} {s.last_name}" if s else ""
            roll   = s.roll_number if s else ""
            w.writerow([r.student_id, name, roll, str(r.date), r.status, r.course or ""])
        resp = make_response(output.getvalue())
        resp.headers["Content-Type"] = "text/csv; charset=utf-8"
        resp.headers["Content-Disposition"] = 'attachment; filename="attendance_export.csv"'
        return resp
    except Exception as e: return jsonify({"error":str(e)}), 500

@app.route("/api/export/teachers", methods=["GET"])
@require_auth
def export_teachers():
    try:
        teachers = TeacherDetail.query.all()
        output   = io.StringIO()
        w = csv.writer(output)
        w.writerow(["ID","Name","Subject","Phone","Email","Joining Date"])
        for t in teachers:
            w.writerow([t.id, t.name if hasattr(t,'name') else f"{getattr(t,'first_name','')} {getattr(t,'last_name','')}",
                       getattr(t,'subject',''), getattr(t,'phone',''), getattr(t,'email',''),
                       t.joining_date.isoformat() if hasattr(t,'joining_date') and t.joining_date else ""])
        resp = make_response(output.getvalue())
        resp.headers["Content-Type"] = "text/csv; charset=utf-8"
        resp.headers["Content-Disposition"] = 'attachment; filename="teachers_export.csv"'
        return resp
    except Exception as e: return jsonify({"error":str(e)}), 500

@app.route("/api/export/batches", methods=["GET"])
@require_auth
def export_batches():
    try:
        batches = Batch.query.all()
        output  = io.StringIO()
        w = csv.writer(output)
        w.writerow(["ID","Name","Capacity","StudentCount"])
        for b in batches:
            count = StudentProfile.query.filter_by(batch_id=b.id).count()
            w.writerow([b.id, b.name, getattr(b,'capacity',''), count])
        resp = make_response(output.getvalue())
        resp.headers["Content-Type"] = "text/csv; charset=utf-8"
        resp.headers["Content-Disposition"] = 'attachment; filename="batches_export.csv"'
        return resp
    except Exception as e: return jsonify({"error":str(e)}), 500

@app.route("/api/student/recommendations", methods=["POST"])
def student_recommendations():
    data    = request.get_json() or {}
    student = data.get("student",{})
    if not student: return jsonify({"error":"No student data"}), 400
    prompt = f"""You are an academic advisor for a coaching institute. Based on this student profile: {student}
Create 5 personalized study recommendations. Be specific, actionable, and encouraging. Focus on: weak subjects, study schedule, exam strategy. Format as numbered list."""
    reply, _ = call_gemini(prompt, is_text=True)
    return jsonify({"recommendations":reply})

@app.route("/api/student/batch-rank", methods=["POST"])
def batch_rank():
    data     = request.get_json() or {}
    csv_text = data.get("csv_text","").strip()
    roll     = data.get("roll","").strip().upper()
    if not roll: return jsonify({"error":"Missing roll"}), 400
    if not csv_text:
        sf = data_path("students_data.csv")
        if os.path.exists(sf):
            with open(sf,encoding="utf-8") as f: csv_text = f.read()
        else: return jsonify({"error":"No data"}), 400
    try:
        students = []
        for row in csv.DictReader(io.StringIO(csv_text)):
            scores = [int(row.get(f"{s}_2024_T{t}","0") or 0)
                      for s in ["Phy","Chem","Math_Bio"] for t in range(1,7)
                      if row.get(f"{s}_2024_T{t}","").strip().isdigit()]
            avg = round(sum(scores)/len(scores),1) if scores else 0
            students.append({"roll":row.get("RollNo",""),"name":row.get("StudentName",""),"batch":row.get("Batch",""),"avg":avg})
        target = next((s for s in students if s["roll"].upper()==roll), None)
        if not target: return jsonify({"error":"Student not found"}), 404
        same_batch = sorted([s for s in students if s["batch"]==target["batch"]],key=lambda x:x["avg"],reverse=True)
        rank = next(i+1 for i,s in enumerate(same_batch) if s["roll"].upper()==roll)
        return jsonify({"rank":rank,"total":len(same_batch),"avg_score":target["avg"],
                        "batch":target["batch"],"percentile":round((1-(rank-1)/len(same_batch))*100,1),"top_3":same_batch[:3]})
    except Exception as e: return jsonify({"error":str(e)}), 500

@app.route("/api/payments/summary", methods=["POST"])
def payments_summary():
    data     = request.get_json() or {}
    csv_text = data.get("csv_text","").strip()
    if not csv_text:
        sf = data_path("students_data.csv")
        if os.path.exists(sf):
            with open(sf,encoding="utf-8") as f: csv_text = f.read()
        else: return jsonify({"error":"No data"}), 400
    try:
        rows = list(csv.DictReader(io.StringIO(csv_text)))
        by_mode={}; by_batch={}; students=[]
        for r in rows:
            m = r.get("PaymentMode","Cash")
            by_mode[m] = by_mode.get(m,0)+int(r.get("FeesPaid",0) or 0)
            b = r.get("Batch","Unknown")
            if b not in by_batch: by_batch[b]={"total_fee":0,"paid":0,"pending":0,"count":0}
            by_batch[b]["total_fee"] += int(r.get("TotalFee",0) or 0)
            by_batch[b]["paid"]      += int(r.get("FeesPaid",0) or 0)
            by_batch[b]["pending"]   += int(r.get("FeesPending",0) or 0)
            by_batch[b]["count"]     += 1
            students.append({"roll":r.get("RollNo",""),"name":r.get("StudentName",""),
                             "batch":r.get("Batch",""),"phone":r.get("Phone",""),
                             "total_fee":int(r.get("TotalFee",0) or 0),"paid":int(r.get("FeesPaid",0) or 0),
                             "pending":int(r.get("FeesPending",0) or 0),"last_payment":r.get("LastPaymentDate",""),
                             "last_amount":int(r.get("LastPaymentAmount",0) or 0),
                             "payment_mode":r.get("PaymentMode",""),"status":r.get("Status","Active")})
        return jsonify({"total_fee":sum(int(r.get("TotalFee",0) or 0) for r in rows),
                        "total_paid":sum(int(r.get("FeesPaid",0) or 0) for r in rows),
                        "total_pending":sum(int(r.get("FeesPending",0) or 0) for r in rows),
                        "fully_paid":sum(1 for r in rows if int(r.get("FeesPending",0) or 0)==0),
                        "has_pending":sum(1 for r in rows if int(r.get("FeesPending",0) or 0)>0),
                        "total_students":len(rows),"by_mode":by_mode,"by_batch":by_batch,"students":students})
    except Exception as e: return jsonify({"error":str(e)}), 500

@app.route("/api/fee-alerts/check", methods=["POST"])
def check_fee_alerts():
    """
    Check fee alerts.
    Supports:
      - due_date (string YYYY-MM-DD): mark overdue if last payment before this date
      - batch (string, optional): filter by batch name
      - course (string, optional): filter by SubjectType
    """
    data      = request.get_json() or {}
    csv_text  = data.get("csv_text","").strip()
    if not csv_text:
        sf = data_path("students_data.csv")
        if os.path.exists(sf):
            with open(sf,encoding="utf-8") as f: csv_text = f.read()
        else: return jsonify({"error":"No student data found"}), 400

    due_date_str = data.get("due_date","").strip()   # e.g. "2025-03-31"
    batch_filter = data.get("batch","").strip().lower()
    course_filter= data.get("course","").strip().lower()

    try:
        if due_date_str:
            due_date = datetime.strptime(due_date_str, "%Y-%m-%d")
        else:
            due_date = datetime.today()   # fallback: overdue today

        alerts = []
        for row in csv.DictReader(io.StringIO(csv_text)):
            pending = int(row.get("FeesPending",0) or 0)
            if pending <= 0: continue
            # Batch/course filter
            if batch_filter and batch_filter not in row.get("Batch","").lower(): continue
            if course_filter and course_filter not in row.get("SubjectType","").lower(): continue
            lp = row.get("LastPaymentDate","")
            try: last_dt = datetime.strptime(lp, "%Y-%m-%d")
            except: last_dt = None
            if last_dt is None or last_dt < due_date:
                days_overdue = (datetime.today() - last_dt).days if last_dt else 999
                alerts.append({
                    "roll":         row.get("RollNo",""),
                    "name":         row.get("StudentName",""),
                    "phone":        row.get("Phone",""),
                    "batch":        row.get("Batch",""),
                    "course":       row.get("SubjectType",""),
                    "pending":      pending,
                    "total_fee":    int(row.get("TotalFee",0) or 0),
                    "last_payment": lp,
                    "days_overdue": days_overdue,
                    "due_date":     due_date_str,
                })
        alerts.sort(key=lambda x: x["pending"], reverse=True)
        return jsonify({"alerts": alerts, "count": len(alerts), "due_date": due_date_str})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/api/expenses", methods=["GET"])
def get_expenses():
    ef = data_path("expenses_data.csv")
    if not os.path.exists(ef): return jsonify({"expenses":[],"stats":{"total":0,"this_month":0,"by_category":{}}})
    try:
        with open(ef,newline="",encoding="utf-8") as f: rows=list(csv.DictReader(f))
        now = datetime.now()
        this_month = sum(int(r.get("Amount",0) or 0) for r in rows if r.get("Date","")[:7]==now.strftime("%Y-%m"))
        total      = sum(int(r.get("Amount",0) or 0) for r in rows)
        cats={}
        for r in rows:
            c=r.get("Category","Other"); cats[c]=cats.get(c,0)+int(r.get("Amount",0) or 0)
        return jsonify({"expenses":rows,"stats":{"total":total,"this_month":this_month,"by_category":cats}})
    except Exception as e: return jsonify({"error":str(e)}), 500

@app.route("/api/expenses", methods=["POST"])
def add_expense():
    d=request.get_json() or {}; ef=data_path("expenses_data.csv")
    fn=["Date","Category","Description","Amount","PaidTo","PaidBy","PaymentMode","Notes"]
    wh=not os.path.exists(ef)
    os.makedirs(os.path.dirname(ef),exist_ok=True)
    with open(ef,"a",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=fn)
        if wh: w.writeheader()
        w.writerow({k:d.get(k,"") for k in fn})
    return jsonify({"ok":True})

@app.route("/api/expenses/<int:idx>", methods=["DELETE"])
def delete_expense(idx):
    ef=data_path("expenses_data.csv")
    if not os.path.exists(ef): return jsonify({"error":"No data"}),404
    try:
        with open(ef,newline="",encoding="utf-8") as f:
            rows=list(csv.DictReader(f)); fn=list(rows[0].keys()) if rows else []
        if idx<0 or idx>=len(rows): return jsonify({"error":"Index out of range"}),404
        rows.pop(idx)
        with open(ef,"w",newline="",encoding="utf-8") as f:
            w=csv.DictWriter(f,fieldnames=fn); w.writeheader(); w.writerows(rows)
        return jsonify({"ok":True})
    except Exception as e: return jsonify({"error":str(e)}),500

@app.route("/api/placements", methods=["GET"])
def get_placements():
    pf=data_path("placements_data.csv")
    if not os.path.exists(pf): return jsonify({"placements":[],"stats":{"total":0,"companies":0,"avg_stipend":0}})
    try:
        with open(pf,newline="",encoding="utf-8") as f: rows=list(csv.DictReader(f))
        stipends=[int(r.get("Stipend",0) or 0) for r in rows if str(r.get("Stipend","")).isdigit()]
        companies=list(set(r.get("Company","") for r in rows if r.get("Company")))
        return jsonify({"placements":rows,"stats":{"total":len(rows),"companies":len(companies),
                        "avg_stipend":round(sum(stipends)/len(stipends)) if stipends else 0}})
    except Exception as e: return jsonify({"error":str(e)}),500

@app.route("/api/placements", methods=["POST"])
def add_placement():
    d=request.get_json() or {}; pf=data_path("placements_data.csv")
    fn=["RollNo","StudentName","Batch","Company","Role","Stipend","Location","PlacementDate","Type","Notes"]
    wh=not os.path.exists(pf)
    os.makedirs(os.path.dirname(pf),exist_ok=True)
    with open(pf,"a",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=fn)
        if wh: w.writeheader()
        w.writerow({k:d.get(k,"") for k in fn})
    return jsonify({"ok":True})

@app.route("/api/staff/payroll", methods=["POST"])
def staff_payroll():
    data=request.get_json() or {}; csv_text=data.get("csv_text","").strip()
    if not csv_text:
        sf=data_path("staff_data.csv")
        if os.path.exists(sf):
            with open(sf,encoding="utf-8") as f: csv_text=f.read()
        else: return jsonify({"error":"No staff data."}),400
    try:
        rows=list(csv.DictReader(io.StringIO(csv_text))); result=[]; total_due=0
        for row in rows:
            salary=int(row.get("Salary",0) or 0); paid=int(row.get("SalaryPaid",0) or 0)
            due=max(0,salary-paid); total_due+=due
            result.append({"name":row.get("StaffName",""),"role":row.get("Role",""),
                           "phone":row.get("Phone",""),"email":row.get("Email",""),
                           "salary":salary,"paid":paid,"due":due,"pay_date":row.get("PayDate",""),
                           "join_date":row.get("JoinDate",""),"status":row.get("Status","Active"),"notes":row.get("Notes","")})
        return jsonify({"staff":result,"total_due":total_due,"count":len(result)})
    except Exception as e: return jsonify({"error":str(e)}),500

@app.route("/api/staff/default", methods=["GET"])
def staff_default():
    sf=data_path("staff_data.csv")
    if not os.path.exists(sf): return jsonify({"csv_text":""})
    with open(sf,encoding="utf-8") as f: return jsonify({"csv_text":f.read()})

@app.route("/api/csv/validate", methods=["POST"])
def csv_validate():
    d=request.get_json() or {}
    try:
        from csv_cleaner import validate_csv
        return jsonify(validate_csv(d.get("csv_text","")))
    except Exception as e: return jsonify({"error":str(e)}),500

@app.route("/api/csv/clean", methods=["POST"])
def csv_clean():
    d=request.get_json() or {}
    try:
        from csv_cleaner import clean_csv
        res=clean_csv(d.get("csv_text",""))
        if "error" in res: return jsonify(res),400
        return jsonify(res)
    except Exception as e: return jsonify({"error":str(e)}),500

@app.route("/api/csv/download-clean", methods=["POST"])
def csv_download_clean():
    d=request.get_json() or {}; filename=d.get("filename","cleaned_data.csv")
    try:
        from csv_cleaner import clean_csv
        res=clean_csv(d.get("csv_text",""))
        if "error" in res: return jsonify(res),400
        resp=make_response(res["cleaned_csv"])
        resp.headers["Content-Type"]="text/csv; charset=utf-8"
        resp.headers["Content-Disposition"]=f'attachment; filename="{filename.replace(".csv","_cleaned.csv")}"'
        return resp
    except Exception as e: return jsonify({"error":str(e)}),500

@app.route("/api/data/files", methods=["GET"])
def data_files_list():
    data_dir=os.path.join(os.path.dirname(__file__),"..","data")
    os.makedirs(data_dir,exist_ok=True)
    files=[]
    for f in os.listdir(data_dir):
        if f.endswith(".csv"):
            path=os.path.join(data_dir,f)
            files.append({"name":f,"size":os.path.getsize(path),"modified":os.path.getmtime(path)})
    return jsonify({"files":sorted(files,key=lambda x:x["modified"],reverse=True)})

@app.route("/api/data/load/<filename>", methods=["GET"])
def data_load_file(filename):
    if ".." in filename or "/" in filename: return jsonify({"error":"Invalid"}),400
    path=data_path(filename)
    if not os.path.exists(path): return jsonify({"error":"File not found"}),404
    with open(path,encoding="utf-8") as f: return jsonify({"csv_text":f.read(),"filename":filename})

@app.route("/api/data/list", methods=["GET"])
def data_list_files():
    """Return all CSV files available in the data/ folder."""
    data_dir = os.path.join(os.path.dirname(__file__), "..", "data")
    files = []
    if os.path.isdir(data_dir):
        for fname in sorted(os.listdir(data_dir)):
            if fname.endswith(".csv"):
                fpath = os.path.join(data_dir, fname)
                size  = os.path.getsize(fpath)
                lines = 0
                try:
                    with open(fpath, encoding="utf-8") as f:
                        lines = sum(1 for _ in f) - 1
                except: pass
                files.append({"filename": fname, "size_kb": round(size/1024, 1), "rows": max(0, lines)})
    return jsonify({"files": files})

@app.route("/api/data/save", methods=["POST"])
def data_save_file():
    d=request.get_json() or {}; filename=d.get("filename","").strip(); csv_text=d.get("csv_text","").strip()
    if not filename or not csv_text: return jsonify({"error":"filename and csv_text required"}),400
    if ".." in filename or "/" in filename: return jsonify({"error":"Invalid filename"}),400
    if not filename.endswith(".csv"): filename+=".csv"
    data_dir=os.path.join(os.path.dirname(__file__),"..","data")
    os.makedirs(data_dir,exist_ok=True)
    with open(os.path.join(data_dir,filename),"w",encoding="utf-8") as f: f.write(csv_text)
    return jsonify({"ok":True,"filename":filename})

@app.route("/api/data/delete/<filename>", methods=["DELETE"])
def data_delete_file(filename):
    if ".." in filename or "/" in filename: return jsonify({"error":"Invalid"}),400
    path=data_path(filename)
    if not os.path.exists(path): return jsonify({"error":"File not found"}),404
    os.remove(path); return jsonify({"ok":True})

@app.route("/api/sample-data/<filename>", methods=["GET"])
def sample_data(filename):
    safe=filename.replace("/","").replace("..",""); path=data_path(safe)
    if not os.path.exists(path): return jsonify({"error":"File not found"}),404
    with open(path,"r") as f: content=f.read()
    resp=make_response(content)
    resp.headers["Content-Type"]="text/csv; charset=utf-8"
    resp.headers["Content-Disposition"]=f'attachment; filename="{safe}"'
    return resp

@app.route("/api/auth/login", methods=["POST"])
def auth_login():
    from auth import login_user
    d=request.get_json() or {}
    res=login_user(d.get("email",""),d.get("password",""),request.remote_addr or "")
    if "error" in res: return jsonify(res),401
    return jsonify(res)

@app.route("/api/auth/logout", methods=["POST"])
def auth_logout():
    from auth import logout_user
    logout_user(get_token()); return jsonify({"ok":True})

@app.route("/api/auth/me", methods=["GET"])
def auth_me():
    from auth import verify_token
    user=verify_token(get_token())
    if not user: return jsonify({"error":"Not authenticated"}),401
    return jsonify({"user":user})

@app.route("/api/auth/permissions", methods=["GET"])
def auth_permissions():
    from auth import get_all_permissions,get_permission_groups
    return jsonify({"all_permissions":get_all_permissions(),"permission_groups":get_permission_groups()})

@app.route("/api/users", methods=["GET"])
@app.route("/api/auth/users", methods=["GET"])
@require_auth
def users_list():
    from auth import list_users; return jsonify({"users":list_users()})

@app.route("/api/users", methods=["POST"])
@app.route("/api/auth/users", methods=["POST"])
@require_auth
def users_create():
    from auth import create_user
    d=request.get_json() or {}
    res=create_user(name=d.get("name",""),email=d.get("email",""),password=d.get("password",""),
                    role_name=d.get("role_name","viewer"),created_by=get_token(),notes=d.get("notes",""))
    if "error" in res: return jsonify(res),400
    return jsonify(res)

@app.route("/api/users/<user_id>", methods=["PATCH","PUT"])
@app.route("/api/auth/users/<user_id>", methods=["PATCH","PUT"])
@require_auth
def users_update(user_id):
    from auth import update_user, verify_token
    updates = request.get_json() or {}
    token   = get_token()
    caller  = verify_token(token)

    sensitive = {"email", "password", "name"}
    changing_sensitive = sensitive.intersection(updates.keys())
    if changing_sensitive:
        if not caller.get("is_super_admin"):
            if caller.get("user_id") != user_id:
                return jsonify({"error": "Only Super Admin can change another user's credentials"}), 403
            if "email" in updates or "password" in updates:
                return jsonify({"error": "Only Super Admin can change email or password"}), 403

    res = update_user(user_id, updates, token)
    if "error" in res: return jsonify(res), 400
    return jsonify(res)

@app.route("/api/users/<user_id>", methods=["DELETE"])
@app.route("/api/auth/users/<user_id>", methods=["DELETE"])
@require_auth
def users_delete(user_id):
    from auth import delete_user
    res=delete_user(user_id,get_token())
    if "error" in res: return jsonify(res),400
    return jsonify(res)

@app.route("/api/roles", methods=["GET"])
@app.route("/api/auth/roles", methods=["GET"])
@require_auth
def roles_list():
    from auth import list_roles; return jsonify({"roles":list_roles()})

@app.route("/api/roles", methods=["POST"])
@app.route("/api/auth/roles", methods=["POST"])
@require_auth
def roles_create():
    from auth import create_role
    d=request.get_json() or {}
    res=create_role(name=d.get("name",""),label=d.get("label",""),description=d.get("description",""),
                    permissions=d.get("permissions",[]),color=d.get("color","#475569"),by_token=get_token())
    if "error" in res: return jsonify(res),400
    return jsonify(res)

@app.route("/api/roles/<role_id>", methods=["PATCH","PUT"])
@app.route("/api/auth/roles/<role_id>", methods=["PATCH","PUT"])
@require_auth
def roles_update(role_id):
    from auth import update_role
    res=update_role(role_id,request.get_json() or {},get_token())
    if "error" in res: return jsonify(res),400
    return jsonify(res)

@app.route("/api/roles/<role_id>", methods=["DELETE"])
@app.route("/api/auth/roles/<role_id>", methods=["DELETE"])
@require_auth
def roles_delete(role_id):
    from auth import delete_role
    res=delete_role(role_id,get_token())
    if "error" in res: return jsonify(res),400
    return jsonify(res)

@app.route("/api/admin/auth-log", methods=["GET"])
@require_auth
def admin_auth_log():
    from auth import get_auth_log, get_db
    raw = get_auth_log(limit=200)
    with get_db() as conn:
        for entry in raw:
            entry["timestamp"] = entry.get("created_at", "")
            uid = entry.get("user_id")
            if uid:
                u = conn.execute("SELECT name, email FROM users WHERE id=?", (uid,)).fetchone()
                if u:
                    entry["name"]  = u["name"]
                    entry["email"] = u["email"]
            if not entry.get("name"):
                entry["name"] = entry.get("user_email", "—")
    return jsonify({"logs": raw})

@app.route("/student_id_cards/", methods=["GET"])
def student_id_cards():
    try:
        students = StudentProfile.query.all()
        result = []
        for s in students:
            enrolled = [c.name for c in s.courses] if s.courses else []
            result.append({
                "id":           s.id,
                "first_name":   s.first_name,
                "last_name":    s.last_name,
                "age":          s.age,
                "barcode_id":   s.barcode_id,
                "roll_number":  s.roll_number,
                "batch_name":   s.batch.name if s.batch else None,
                "courses":      enrolled,
                "joining_date": s.joining_date.isoformat() if s.joining_date else None,
            })
        return jsonify(result), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/student_id_cards/<int:id>/regenerate", methods=["POST"])
def regen_id_card_barcode(id):
    from modules.student import generate_barcode
    try:
        s = StudentProfile.query.get(id)
        if not s: return jsonify({"error": "Student not found"}), 404
        s.barcode_id = generate_barcode()
        db.session.commit()
        return jsonify({"barcode_id": s.barcode_id}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": str(e)}), 500

@app.route("/api/admin/stats", methods=["GET"])
def admin_stats():
    try:
        from database import get_admin_stats; return jsonify(get_admin_stats())
    except Exception: return jsonify({"total_sessions":0,"today_sessions":0,"flagged":0,"unique_users":0})

@app.route("/api/admin/cleanup", methods=["POST"])
@require_auth
def manual_cleanup():
    from database import cleanup_old_records
    d=request.get_json() or {}
    return jsonify({"ok":True,"deleted":cleanup_old_records(int(d.get("days",22)))})

@app.route("/api/tokens", methods=["GET"])
def get_tokens():
    try:
        from tokens import get_token_registry,TOPIC_SUGGESTIONS
        return jsonify({"tokens":get_token_registry(),"suggestions":TOPIC_SUGGESTIONS})
    except Exception: return jsonify({"tokens":{},"suggestions":[]})

@app.route("/api/overview", methods=["GET"])
def overview():
    stats={"students":0,"teachers":0,"courses":0,"batches":0,
           "total_fee":0,"total_paid":0,"total_pending":0,"expenses_this_month":0,"staff_due":0}
    try:
        stats["students"]=db.session.query(StudentProfile).count()
        stats["teachers"]=db.session.query(TeacherDetail).count()
        stats["courses"] =db.session.query(Course).count()
        stats["batches"] =db.session.query(Batch).count()
    except Exception: pass
    for fname,keys in [("students_data.csv",["TotalFee","FeesPaid","FeesPending"]),
                       ("expenses_data.csv",None),("staff_data.csv",None)]:
        path=data_path(fname)
        if not os.path.exists(path): continue
        try:
            with open(path,encoding="utf-8") as f: rows=list(csv.DictReader(f))
            if fname=="students_data.csv":
                stats["total_fee"]    =sum(int(r.get("TotalFee",0) or 0) for r in rows)
                stats["total_paid"]   =sum(int(r.get("FeesPaid",0) or 0) for r in rows)
                stats["total_pending"]=sum(int(r.get("FeesPending",0) or 0) for r in rows)
            elif fname=="expenses_data.csv":
                now=datetime.now()
                stats["expenses_this_month"]=sum(int(r.get("Amount",0) or 0) for r in rows if r.get("Date","")[:7]==now.strftime("%Y-%m"))
            elif fname=="staff_data.csv":
                stats["staff_due"]=sum(max(0,int(r.get("Salary",0) or 0)-int(r.get("SalaryPaid",0) or 0)) for r in rows)
        except: pass
    return jsonify(stats)

@app.route("/", methods=["GET"])
def index(): return jsonify({"status":"Flipflop Digital Learning API v5 ok"})

@app.route("/api/fee-alerts/settings", methods=["GET"])
@require_auth
def fee_alert_settings_get():
    from auth import get_db
    with get_db() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS fee_alert_settings
            (id INTEGER PRIMARY KEY, days_threshold INTEGER, check_time TEXT,
             whatsapp_enabled INTEGER, sms_enabled INTEGER,
             twilio_sid TEXT, twilio_token TEXT, twilio_from TEXT,
             message_template TEXT, updated_at TEXT)""")
        row = conn.execute("SELECT * FROM fee_alert_settings WHERE id=1").fetchone()
        if row:
            return jsonify(dict(row))
        return jsonify({"days_threshold": 30, "check_time": "09:00",
                        "whatsapp_enabled": 0, "sms_enabled": 0,
                        "twilio_sid": "", "twilio_token": "", "twilio_from": "",
                        "message_template": "Dear {name}, your fee of Rs.{pending} is overdue by {days} days. Please pay at the earliest. - FlipFlop Digital Learning"})

@app.route("/api/fee-alerts/settings", methods=["POST"])
@require_auth
def fee_alert_settings_save():
    from auth import get_db
    d = request.get_json() or {}
    with get_db() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS fee_alert_settings
            (id INTEGER PRIMARY KEY, days_threshold INTEGER, check_time TEXT,
             whatsapp_enabled INTEGER, sms_enabled INTEGER,
             twilio_sid TEXT, twilio_token TEXT, twilio_from TEXT,
             message_template TEXT, updated_at TEXT)""")
        conn.execute("""INSERT INTO fee_alert_settings
            (id, days_threshold, check_time, whatsapp_enabled, sms_enabled,
             twilio_sid, twilio_token, twilio_from, message_template, updated_at)
            VALUES (1,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
             days_threshold=excluded.days_threshold, check_time=excluded.check_time,
             whatsapp_enabled=excluded.whatsapp_enabled, sms_enabled=excluded.sms_enabled,
             twilio_sid=excluded.twilio_sid, twilio_token=excluded.twilio_token,
             twilio_from=excluded.twilio_from, message_template=excluded.message_template,
             updated_at=excluded.updated_at""",
            (d.get("days_threshold", 30), d.get("check_time", "09:00"),
             int(d.get("whatsapp_enabled", 0)), int(d.get("sms_enabled", 0)),
             d.get("twilio_sid", ""), d.get("twilio_token", ""), d.get("twilio_from", ""),
             d.get("message_template", ""), datetime.now().isoformat()))
    return jsonify({"ok": True})

@app.route("/api/fee-alerts/send", methods=["POST"])
@require_auth
def fee_alert_send_now():
    from auth import get_db
    d = request.get_json() or {}
    csv_text = d.get("csv_text", "")
    if not csv_text:
        sf = data_path("students_data.csv")
        if os.path.exists(sf):
            with open(sf, encoding="utf-8") as f: csv_text = f.read()
    if not csv_text:
        return jsonify({"error": "No student data. Upload students_data.csv first."}), 400

    with get_db() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS fee_alert_settings
            (id INTEGER PRIMARY KEY, days_threshold INTEGER, check_time TEXT,
             whatsapp_enabled INTEGER, sms_enabled INTEGER,
             twilio_sid TEXT, twilio_token TEXT, twilio_from TEXT,
             message_template TEXT, updated_at TEXT)""")
        cfg = conn.execute("SELECT * FROM fee_alert_settings WHERE id=1").fetchone()

    threshold = int(d.get("days_threshold", cfg["days_threshold"] if cfg else 30))
    template  = cfg["message_template"] if cfg else "Dear {name}, fee of Rs.{pending} is overdue by {days} days."
    twilio_sid   = cfg["twilio_sid"]   if cfg else ""
    twilio_token = cfg["twilio_token"] if cfg else ""
    twilio_from  = cfg["twilio_from"]  if cfg else ""
    use_sms      = bool(cfg and cfg["sms_enabled"] and twilio_sid and twilio_token and twilio_from)
    use_wa       = bool(cfg and cfg["whatsapp_enabled"] and twilio_sid and twilio_token and twilio_from)

    today = datetime.today()
    sent = []; failed = []; skipped = []

    for row in csv.DictReader(io.StringIO(csv_text)):
        pending = int(row.get("FeesPending", 0) or 0)
        if pending <= 0: continue
        lp = row.get("LastPaymentDate", "")
        try: days_over = (today - datetime.strptime(lp, "%Y-%m-%d")).days
        except: days_over = 0
        if days_over < threshold: continue

        phone = str(row.get("Phone", "")).strip()
        name  = row.get("StudentName", "Student")
        if not phone: skipped.append(name); continue

        msg = template.format(name=name, pending=pending, days=days_over,
                              roll=row.get("RollNo", ""), batch=row.get("Batch", ""))

        if use_sms or use_wa:
            try:
                from twilio.rest import Client as TwilioClient
                tc = TwilioClient(twilio_sid, twilio_token)
                to_num = f"whatsapp:+91{phone.lstrip('0')}" if use_wa else f"+91{phone.lstrip('0')}"
                fr_num = f"whatsapp:{twilio_from}" if use_wa else twilio_from
                tc.messages.create(body=msg, from_=fr_num, to=to_num)
                sent.append({"name": name, "phone": phone, "pending": pending})
            except Exception as e:
                failed.append({"name": name, "phone": phone, "error": str(e)})
        else:
            skipped.append(name)

    return jsonify({"ok": True, "sent": len(sent), "failed": len(failed),
                    "skipped": len(skipped), "details": sent[:20],
                    "errors": failed[:10],
                    "note": "Install twilio and configure Twilio credentials in Settings to enable SMS/WhatsApp sending."
                            if not (use_sms or use_wa) else ""})

@app.route("/api/admin/data-cleanup", methods=["POST"])
@require_auth
def data_cleanup():
    d = request.get_json() or {}
    deleted = {}
    try:
        if d.get("old_scan_sessions", False):
            cutoff = datetime.utcnow().replace(hour=0, minute=0, second=0)
            old = ScanSession.query.filter(ScanSession.is_active == False,
                  ScanSession.ended_at < cutoff).all()
            for s in old:
                ScanRecord.query.filter_by(session_id=s.id).delete()
                db.session.delete(s)
            deleted["scan_sessions"] = len(old)

        if d.get("orphaned_attend", False):
            valid_ids = {s.id for s in StudentProfile.query.with_entities(StudentProfile.id).all()}
            orphaned = Attend.query.filter(~Attend.student_id.in_(valid_ids)).all()
            for a in orphaned: db.session.delete(a)
            deleted["orphaned_attendance"] = len(orphaned)

        if d.get("old_activity_log", False):
            days = int(d.get("activity_days", 90))
            cutoff = datetime.utcnow().replace(hour=0)
            import sqlalchemy
            old_acts = db.session.query(ActivityLog).filter(
                ActivityLog.created_at < (datetime.utcnow() - __import__('datetime').timedelta(days=days))
            ).all() if hasattr(ActivityLog, 'created_at') else []
            for a in old_acts: db.session.delete(a)
            deleted["activity_log"] = len(old_acts)

        db.session.commit()
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": str(e)}), 500

    try:
        from database import cleanup_old_records
        if d.get("old_ai_sessions", False):
            deleted["ai_sessions"] = cleanup_old_records(int(d.get("ai_days", 30)))
    except: pass

    return jsonify({"ok": True, "deleted": deleted})

@app.route("/api/prompts", methods=["GET"])
@require_auth
def get_prompts():
    from auth import get_db
    with get_db() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS saved_prompts
            (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL,
             prompt_text TEXT NOT NULL, category TEXT, created_by TEXT,
             created_at TEXT, is_global INTEGER DEFAULT 0)""")
        rows = conn.execute(
            "SELECT * FROM saved_prompts ORDER BY created_at DESC").fetchall()
    return jsonify({"prompts": [dict(r) for r in rows]})

@app.route("/api/prompts", methods=["POST"])
@require_auth
def save_prompt():
    from auth import get_db, verify_token
    d     = request.get_json() or {}
    token = get_token()
    user  = verify_token(token)
    with get_db() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS saved_prompts
            (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL,
             prompt_text TEXT NOT NULL, category TEXT, created_by TEXT,
             created_at TEXT, is_global INTEGER DEFAULT 0)""")
        conn.execute("""INSERT INTO saved_prompts
            (title, prompt_text, category, created_by, created_at, is_global)
            VALUES (?,?,?,?,?,?)""",
            (d.get("title", ""), d.get("prompt_text", ""),
             d.get("category", "general"), user.get("name", "Staff"),
             datetime.now().isoformat(), int(d.get("is_global", 0))))
    return jsonify({"ok": True})

@app.route("/api/prompts/<int:prompt_id>", methods=["DELETE"])
@require_auth
def delete_prompt(prompt_id):
    from auth import get_db
    with get_db() as conn:
        conn.execute("DELETE FROM saved_prompts WHERE id=?", (prompt_id,))
    return jsonify({"ok": True})

@socketio.on("join_session")
def ws_join_session(data):
    session_id = str(data.get("session_id",""))
    if session_id:
        join_room(f"session_{session_id}")
        emit("joined", {"session_id": session_id, "msg": "Watching session live"})

@socketio.on("leave_session")
def ws_leave_session(data):
    session_id = str(data.get("session_id",""))
    if session_id:
        leave_room(f"session_{session_id}")

@socketio.on("mobile_scan")
def ws_mobile_scan(data):
    session_id = int(data.get("session_id", 0))
    barcode_id = str(data.get("barcode_id","")).strip().upper()
    if not session_id or not barcode_id:
        emit("scan_result", {"ok": False, "error": "Missing session_id or barcode_id"})
        return

    with app.app_context():
        try:
            session_obj = ScanSession.query.get(session_id)
            if not session_obj or not session_obj.is_active:
                emit("scan_result", {"ok": False, "error": "Session not active"})
                return

            student = StudentProfile.query.filter_by(barcode_id=barcode_id).first()
            if not student:
                result = {"ok": False, "session_id": session_id, "error": f"Unknown barcode: {barcode_id}", "barcode_id": barcode_id}
                emit("scan_result", result)
                socketio.emit("scan_event", result, room=f"session_{session_id}")
                return

            already = ScanRecord.query.filter_by(session_id=session_id, student_id=student.id).first()
            if already:
                result = {"ok": False, "session_id": session_id, "duplicate": True,
                          "error": f"{student.first_name} {student.last_name} already scanned",
                          "student_name": f"{student.first_name} {student.last_name}",
                          "barcode_id": barcode_id}
                emit("scan_result", result)
                socketio.emit("scan_event", result, room=f"session_{session_id}")
                return

            minutes_elapsed = (datetime.utcnow() - session_obj.started_at).total_seconds() / 60
            status = "Late" if minutes_elapsed > session_obj.late_after else "Present"

            scan = ScanRecord(session_id=session_id, student_id=student.id, barcode_id=barcode_id, status=status)
            db.session.add(scan)

            existing = Attend.query.filter_by(student_id=student.id, date=session_obj.date).first()
            if existing:
                existing.status = status
            else:
                db.session.add(Attend(student_id=student.id, date=session_obj.date,
                                      status=status, course=session_obj.course or None))
            db.session.commit()

            result = {
                "ok": True,
                "session_id": session_id,
                "student_name": f"{student.first_name} {student.last_name}",
                "barcode_id": barcode_id,
                "status": status,
                "scanned_at": datetime.utcnow().strftime("%H:%M:%S"),
                "roll_number": student.roll_number or "",
                "batch": student.batch.name if student.batch else "",
            }
            emit("scan_result", result)
            socketio.emit("scan_event", result, room=f"session_{session_id}")

        except Exception as e:
            db.session.rollback()
            result = {"ok": False, "error": str(e)}
            emit("scan_result", result)

@socketio.on("scanner_joined_room")
def ws_scanner_joined(data):
    session_id = str(data.get("session_id", ""))
    if session_id:
        join_room(f"session_{session_id}")
        socketio.emit("scanner_joined", {"session_id": int(session_id)}, room=f"session_{session_id}", include_self=False)

@socketio.on("scanner_left_room")
def ws_scanner_left(data):
    session_id = str(data.get("session_id", ""))
    if session_id:
        leave_room(f"session_{session_id}")
        socketio.emit("scanner_left", {"session_id": int(session_id)}, room=f"session_{session_id}", include_self=False)

def ws_end_session(data):
    session_id = int(data.get("session_id", 0))
    if not session_id:
        return
    with app.app_context():
        try:
            session_obj = ScanSession.query.get(session_id)
            if not session_obj: return
            session_obj.is_active = False
            session_obj.ended_at  = datetime.utcnow()
            scanned_ids = {sr.student_id for sr in session_obj.scans}
            all_students = list(session_obj.batch.students) if session_obj.batch_id and session_obj.batch else StudentProfile.query.all()
            absent_count = 0
            for student in all_students:
                if student.id not in scanned_ids:
                    existing = Attend.query.filter_by(student_id=student.id, date=session_obj.date).first()
                    if existing: existing.status = "Absent"
                    else: db.session.add(Attend(student_id=student.id, date=session_obj.date, status="Absent", course=session_obj.course or None))
                    absent_count += 1
            db.session.commit()
            socketio.emit("session_ended", {"scanned": len(scanned_ids), "absent": absent_count}, room=f"session_{session_id}")
        except Exception as e:
            db.session.rollback()

def _process_scan(session_id: int, barcode_id: str):
    """Shared logic: process a barcode scan and broadcast via WebSocket."""
    barcode_id = barcode_id.strip().upper()
    if not barcode_id:
        return {"ok": False, "error": "Empty barcode"}, 400

    sess = ScanSession.query.get(session_id)
    if not sess or not sess.is_active:
        return {"ok": False, "error": "Session not found or already ended"}, 404

    student = StudentProfile.query.filter_by(barcode_id=barcode_id).first()
    if not student:
        result = {"ok": False, "session_id": session_id,
                  "error": f"No student found for barcode: {barcode_id}",
                  "barcode_id": barcode_id}
        socketio.emit("scan_event", result, room=f"session_{session_id}")
        return result, 404

    already = ScanRecord.query.filter_by(session_id=session_id, student_id=student.id).first()
    if already:
        result = {"ok": False, "session_id": session_id, "duplicate": True,
                  "error": f"{student.first_name} {student.last_name} already scanned",
                  "student_name": f"{student.first_name} {student.last_name}",
                  "barcode_id": barcode_id}
        socketio.emit("scan_event", result, room=f"session_{session_id}")
        return result, 409

    mins   = (datetime.utcnow() - sess.started_at).total_seconds() / 60
    status = "Late" if mins > sess.late_after else "Present"

    db.session.add(ScanRecord(session_id=session_id, student_id=student.id,
                              barcode_id=barcode_id, status=status))
    ex = Attend.query.filter_by(student_id=student.id, date=sess.date).first()
    if ex:
        ex.status = status
    else:
        db.session.add(Attend(student_id=student.id, date=sess.date,
                              status=status, course=sess.course or None))
    db.session.commit()

    result = {
        "ok": True, "session_id": session_id,
        "student_name": f"{student.first_name} {student.last_name}",
        "barcode_id": barcode_id, "status": status,
        "scanned_at": datetime.utcnow().strftime("%H:%M:%S"),
        "roll_number": student.roll_number or "",
        "batch": student.batch.name if student.batch else "",
    }
    socketio.emit("scan_event", result, room=f"session_{session_id}")
    return result, 200


@app.route("/api/scan/<int:session_id>", methods=["POST"])
def webhook_scan_post(session_id):
    """
    POST webhook — used by Barcode to PC app.
    Body: { "barcode": "FF001" }  OR  form field 'barcode'
    """
    data       = request.get_json(silent=True) or {}
    barcode_id = (data.get("barcode") or data.get("barcode_id") or
                  request.form.get("barcode") or request.args.get("barcode", ""))
    result, status = _process_scan(session_id, barcode_id)
    return jsonify(result), status


@app.route("/api/scan/<int:session_id>/<path:barcode_id>", methods=["GET"])
def webhook_scan_get(session_id, barcode_id):
    """
    GET webhook — scan and open URL style apps.
    URL: /api/scan/1/FF001
    Returns plain text so apps can show it as a notification.
    """
    result, status = _process_scan(session_id, barcode_id)
    # Return plain text so apps can read the result easily
    if result.get("ok"):
        msg = f"OK: {result['student_name']} - {result['status']}"
    elif result.get("duplicate"):
        msg = f"DUPLICATE: {result.get('student_name','?')} already scanned"
    else:
        msg = f"ERROR: {result.get('error','Unknown error')}"
    resp = make_response(msg, status)
    resp.headers["Content-Type"] = "text/plain"
    return resp


@app.route("/api/session/<int:session_id>/qr", methods=["GET"])
def session_qr(session_id):
    """Generate QR code for the webhook URL (for Barcode to PC app setup)."""
    # Use the actual backend host — works on LAN and internet
    backend_host = request.args.get("backend", request.host_url.rstrip("/"))
    webhook_url  = f"{backend_host}/api/scan/{session_id}"
    try:
        import qrcode as _qr, io as _io
        qr = _qr.QRCode(box_size=8, border=2)
        qr.add_data(webhook_url)
        qr.make(fit=True)
        img = qr.make_image(fill_color="black", back_color="white")
        buf = _io.BytesIO()
        img.save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode()
        return jsonify({
            "qr":          f"data:image/png;base64,{b64}",
            "webhook_url": webhook_url,
            "get_example": f"{webhook_url}/BARCODE123",
        })
    except Exception as e:
        return jsonify({"error": str(e), "webhook_url": webhook_url}), 500

with app.app_context():
    db.create_all()
    try:
        from database import init_db; init_db()
    except Exception as e: print(f"DB init: {e}")
    print("Backend ready - port 5000")


@app.route("/.well-known/appspecific/com.chrome.devtools.json")
def chrome_devtools():
    return jsonify({}), 200

if __name__ == "__main__":
    print("=" * 55)
    print("  FlipFlop Digital Learning — Backend")
    print("=" * 55)
    if GEMINI_KEY:
        print(f"  ✅ GEMINI_API_KEY loaded ({GEMINI_KEY[:8]}...)")
    else:
        print("  ❌ GEMINI_API_KEY NOT SET — AI features will not work!")
        print("     Fix: create backend/.env with GEMINI_API_KEY=your_key")
        print("     Get key free at: https://aistudio.google.com/apikey")
    print("  🌐 Backend: http://localhost:5000")
    print("=" * 55)
    with app.app_context():
        db.create_all()
        try:
            from auth import init_auth_tables
            init_auth_tables()
        except Exception as e:
            print(f"  ⚠ Auth init: {e}")
        try:
            from database import init_db
            init_db()
        except Exception as e:
            print(f"  ⚠ DB init: {e}")
    socketio.run(app, debug=False, host="0.0.0.0", port=5000, allow_unsafe_werkzeug=True)
