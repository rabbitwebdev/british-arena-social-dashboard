"""Organisation-isolated TV configuration, public screen tokens and social counts.

Never expose a tenant screen with legacy global /api/config or /api/counts.
All company writes require authenticated membership and same-origin protection.
"""
import hashlib
import json
import os
import secrets
import sqlite3
import time
from urllib.parse import urlsplit, parse_qs
from contextlib import closing

import tenant_meta
import meta_connect

ALLOWED={"title","subtitle","accent","background","logo","facebook_url",
         "instagram_url","newsletter_url","slides","animation","rotation_seconds","qr_enabled","qr_facebook","qr_instagram","qr_position","qr_size","show_facebook_followers","show_instagram_followers","show_facebook_likes","targets","font_sizes","qr_facebook_label","qr_instagram_label","qr_facebook_show_label","qr_instagram_show_label"}
MAX_CONFIG=100000
DEFAULT={"title":"My Social Wall","subtitle":"Follow us on social media",
         "accent":"#f04438","background":"#0B1F55","logo":"",
         "facebook_url":"","instagram_url":"","newsletter_url":"",
         "slides":[],"animation":"celebrate","rotation_seconds":12,
         "qr_enabled":False,"qr_facebook":True,"qr_instagram":False,
         "qr_position":"below","qr_size":180,
         "qr_facebook_label":"Scan for Facebook","qr_instagram_label":"Scan for Instagram",
         "qr_facebook_show_label":True,"qr_instagram_show_label":True,
         "show_facebook_followers":True,"show_instagram_followers":True,
         "show_facebook_likes":False,"targets":{},"font_sizes":{}}
ANIMATIONS={"celebrate","football","confetti","none"}

def _db(path):
    db=sqlite3.connect(str(path),timeout=15)
    db.execute("PRAGMA foreign_keys=ON")
    return db

def init(path):
    with closing(_db(path)) as db:
        with db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS company_screen_config(
              org_id TEXT PRIMARY KEY, draft TEXT NOT NULL, published TEXT NOT NULL,
              draft_version INTEGER NOT NULL DEFAULT 0,
              published_version INTEGER NOT NULL DEFAULT 0,
              updated_at INTEGER NOT NULL DEFAULT 0,
              FOREIGN KEY(org_id) REFERENCES organisations(id));
            CREATE TABLE IF NOT EXISTS company_screen_keys(
              org_id TEXT PRIMARY KEY, key_hash TEXT NOT NULL UNIQUE,
              created_at INTEGER NOT NULL,
              FOREIGN KEY(org_id) REFERENCES organisations(id));
            CREATE TABLE IF NOT EXISTS company_qr_scans(
              org_id TEXT NOT NULL,
              day TEXT NOT NULL,
              network TEXT NOT NULL,
              source TEXT NOT NULL,
              medium TEXT NOT NULL,
              campaign TEXT NOT NULL,
              scans INTEGER NOT NULL DEFAULT 0,
              PRIMARY KEY(org_id,day,network,source,medium,campaign),
              FOREIGN KEY(org_id) REFERENCES organisations(id));
            CREATE INDEX IF NOT EXISTS company_qr_scans_day_idx
              ON company_qr_scans(org_id,day);
            CREATE TABLE IF NOT EXISTS company_follower_baselines(
              org_id TEXT NOT NULL,
              network TEXT NOT NULL CHECK(network IN ('facebook','instagram','facebook_likes')),
              starting_count INTEGER NOT NULL CHECK(starting_count >= 0),
              started_at INTEGER NOT NULL,
              PRIMARY KEY(org_id,network),
              FOREIGN KEY(org_id) REFERENCES organisations(id));
            CREATE TABLE IF NOT EXISTS company_social_counts(
              org_id TEXT PRIMARY KEY,
              facebook_count INTEGER, instagram_count INTEGER,
              last_success_at INTEGER, last_attempt_at INTEGER,
              status TEXT NOT NULL DEFAULT 'not_connected',
              FOREIGN KEY(org_id) REFERENCES organisations(id));
            """)
            # Existing tenant databases gain this column without losing prior counts.
            columns={col[1] for col in db.execute("PRAGMA table_info(company_social_counts)")}
            if "facebook_likes" not in columns:
                db.execute("ALTER TABLE company_social_counts ADD COLUMN facebook_likes INTEGER")
    import tenant_targets
    tenant_targets.init(path)

def _check_config(config):
    if not isinstance(config,dict) or set(config)-ALLOWED:
        raise ValueError("Invalid screen configuration")
    clean={**DEFAULT,**config}
    for field in ("title","subtitle","logo","facebook_url","instagram_url","newsletter_url"):
        if not isinstance(clean[field],str) or len(clean[field])>500:
            raise ValueError("Invalid "+field)
    for field in ("accent","background"):
        color=clean[field]
        if not isinstance(color,str) or len(color)!=7 or not color.startswith("#") or any(c not in "0123456789abcdefABCDEF" for c in color[1:]):
            raise ValueError("Invalid colour")
    if clean["animation"] not in ANIMATIONS:
        raise ValueError("Unknown animation")
    for field in ("qr_enabled","qr_facebook","qr_instagram",
                  "show_facebook_followers","show_instagram_followers","show_facebook_likes",
                  "qr_facebook_show_label","qr_instagram_show_label"):
        if type(clean[field]) is not bool:
            raise ValueError("Invalid "+field)
    for network in ("facebook","instagram"):
        field="qr_"+network+"_label"
        label=clean[field]
        if not isinstance(label,str) or len(label)>100:
            raise ValueError("QR labels must be 100 characters or fewer")
        clean[field]=label.strip()
        if clean["qr_"+network+"_show_label"] and not clean[field]:
            raise ValueError("Enter a "+network.title()+" QR label or hide it")
    if clean["qr_enabled"] and not (clean["qr_facebook"] or clean["qr_instagram"]):
        raise ValueError("Choose at least one social QR code")
    if clean["qr_position"] not in ("below","side"):
        raise ValueError("Unknown QR placement")
    if type(clean["qr_size"]) is not int or not 120<=clean["qr_size"]<=280:
        raise ValueError("Invalid QR size")
    for platform, field in (("facebook","facebook_url"),("instagram","instagram_url")):
        url=clean[field].strip()
        if url:
            parsed=urlsplit(url)
            hostname=(parsed.hostname or "").lower()
            allowed={"facebook.com","www.facebook.com","m.facebook.com","fb.com"} if platform=="facebook" else {"instagram.com","www.instagram.com"}
            if parsed.scheme!="https" or hostname not in allowed or parsed.username or parsed.password or parsed.port:
                raise ValueError("Enter an official HTTPS "+platform.title()+" page URL")
        if clean["qr_enabled"] and clean["qr_"+platform] and not url:
            raise ValueError("Add a "+platform.title()+" page URL before enabling its QR code")
    if type(clean["rotation_seconds"]) is not int or not 5<=clean["rotation_seconds"]<=120:
        raise ValueError("Invalid rotation")
    sizes=clean["font_sizes"]
    if not isinstance(sizes,dict) or set(sizes)-{
            "heading","subtitle","counts","labels","countdowns",
            "slide_title","slide_text","celebration","footer"}:
        raise ValueError("Invalid font size settings")
    for key,value in sizes.items():
        if type(value) is not int or not 60<=value<=160:
            raise ValueError("Font sizes must be from 60 to 160 percent")
    import tenant_targets
    clean["targets"]=tenant_targets.validate(clean["targets"])
    if not isinstance(clean["slides"],list) or len(clean["slides"])>20:
        raise ValueError("Too many slides")
    for slide in clean["slides"]:
        if not isinstance(slide,dict) or set(slide)-{"title","description","image","duration"}:
            raise ValueError("Invalid slide")
        for field in ("title","description","image"):
            if not isinstance(slide.get(field,""),str) or len(slide.get(field,""))>1500:
                raise ValueError("Invalid slide text")
        if type(slide.get("duration",10)) is not int or not 5<=slide.get("duration",10)<=120:
            raise ValueError("Invalid slide duration")
    if len(json.dumps(clean))>MAX_CONFIG:
        raise ValueError("Configuration too large")
    return clean


def qr_target(settings,network):
    """Only published, enabled, official social-page URLs can be encoded."""
    if network not in ("facebook","instagram") or not settings.get("qr_enabled",False):
        return None
    if not settings.get("qr_"+network, True):
        return None
    url=settings.get(network+"_url","")
    try:
        config=_check_config(settings)
    except (ValueError,TypeError):
        return None
    return config[network+"_url"].strip() or None

def tracked_qr_url(screen_key,network):
    """Public QR points at the on-site redirect, never directly to Meta."""
    if network not in ("facebook","instagram"):
        raise ValueError("Unsupported QR network")
    return os.environ["PUBLIC_ORIGIN"].rstrip("/")+"/q/"+screen_key+"/"+network


def record_qr_scan(path,org,network,destination):
    """Aggregate redirect counts by UTC day and published UTM labels; no PII."""
    query=parse_qs(urlsplit(destination).query,keep_blank_values=True)
    def utm(name):
        return (query.get("utm_"+name,[""])[0] or "")[:100]
    day=time.strftime("%Y-%m-%d",time.gmtime())
    with closing(_db(path)) as db:
        with db:
            db.execute("""INSERT INTO company_qr_scans
                (org_id,day,network,source,medium,campaign,scans)
                VALUES(?,?,?,?,?,?,1)
                ON CONFLICT(org_id,day,network,source,medium,campaign)
                DO UPDATE SET scans=scans+1""",
                (org,day,network,utm("source"),utm("medium"),utm("campaign")))


def qr_scan_report(path,org):
    """Return aggregated scan totals and breakdowns scoped to this company."""
    today=time.strftime("%Y-%m-%d",time.gmtime())
    with closing(_db(path)) as db:
        rows=db.execute("""SELECT day,network,source,medium,campaign,scans
            FROM company_qr_scans WHERE org_id=? ORDER BY day DESC""",(org,)).fetchall()
    from datetime import date,timedelta
    cutoff7=(date.fromisoformat(today)-timedelta(days=6)).isoformat()
    cutoff30=(date.fromisoformat(today)-timedelta(days=29)).isoformat()
    totals={"all":0,"last7":0,"last30":0,"facebook":0,"instagram":0}
    campaigns={}
    daily={}
    for day,network,source,medium,campaign,count in rows:
        totals["all"]+=count
        totals[network]+=count
        if day>=cutoff7:totals["last7"]+=count
        if day>=cutoff30:totals["last30"]+=count
        key=(network,source,medium,campaign)
        campaigns[key]=campaigns.get(key,0)+count
        daily[day]=daily.get(day,0)+count
    return {"totals":totals,
        "campaigns":[{"network":key[0],"source":key[1],"medium":key[2],
                      "campaign":key[3],"scans":count}
                     for key,count in sorted(campaigns.items(),
                         key=lambda item:-item[1])[:50]],
        "daily":[{"day":day,"scans":count} for day,count in
                 sorted(daily.items(),reverse=True)[:30]],
        "timezone":"UTC","count_type":"redirects"}


def qr_svg(url):
    """Render a local, offline, scannable SVG QR. No third-party request."""
    import io
    import segno
    output=io.BytesIO()
    segno.make(url,error="h").save(output,kind="svg",scale=6,
                                  border=4,light="#ffffff",dark="#000000")
    return output.getvalue()

def _ensure(db,org):
    db.execute("""INSERT OR IGNORE INTO company_screen_config
       (org_id,draft,published,draft_version,published_version,updated_at)
       VALUES (?,?,?,?,?,?)""",
       (org,json.dumps(DEFAULT),json.dumps(DEFAULT),0,0,int(time.time())))

def get_config(path,org,published=False):
    with closing(_db(path)) as db:
        with db:
            _ensure(db,org)
            row=db.execute("""SELECT draft,published,draft_version,published_version
                   FROM company_screen_config WHERE org_id=?""",(org,)).fetchone()
    i=1 if published else 0
    return {"settings":json.loads(row[i]),"version":row[3] if published else row[2],
            "published_version":row[3]}

def save_config(path,org,config):
    clean=_check_config(config)
    # Uploaded media references must belong to the same company and exist.
    import tenant_media
    tenant_media.validate_settings(path,org,clean)
    with closing(_db(path)) as db:
        with db:
            _ensure(db,org)
            db.execute("""UPDATE company_screen_config SET draft=?,
                draft_version=draft_version+1,updated_at=? WHERE org_id=?""",
                (json.dumps(clean,separators=(",",":")),int(time.time()),org))
            version=db.execute("SELECT draft_version FROM company_screen_config WHERE org_id=?",(org,)).fetchone()[0]
    return version

def publish(path,org):
    with closing(_db(path)) as db:
        with db:
            _ensure(db,org)
            db.execute("""UPDATE company_screen_config
              SET published=draft,published_version=published_version+1,
                  updated_at=? WHERE org_id=?""",(int(time.time()),org))
            version=db.execute("SELECT published_version FROM company_screen_config WHERE org_id=?",(org,)).fetchone()[0]
    import tenant_targets
    tenant_targets.after_publish(path,org,get_config(path,org,True)["settings"])
    return version

def rotate_screen_key(path,org):
    raw=secrets.token_urlsafe(40)
    digest=hashlib.sha256(raw.encode()).hexdigest()
    with closing(_db(path)) as db:
        with db:
            db.execute("""INSERT INTO company_screen_keys VALUES (?,?,?)
                  ON CONFLICT(org_id) DO UPDATE SET
                  key_hash=excluded.key_hash,created_at=excluded.created_at""",
                  (org,digest,int(time.time())))
    return raw

def screen_org(path,raw):
    if not isinstance(raw,str) or len(raw)<40 or len(raw)>100:
        return None
    digest=hashlib.sha256(raw.encode()).hexdigest()
    with closing(_db(path)) as db:
        row=db.execute("SELECT org_id FROM company_screen_keys WHERE key_hash=?",(digest,)).fetchone()
    return row[0] if row else None

def connection_health(path,org):
    with closing(_db(path)) as db:
        row=db.execute("""SELECT facebook_count,instagram_count,last_success_at,
                 last_attempt_at,status,facebook_likes FROM company_social_counts WHERE org_id=?""",(org,)).fetchone()
    connected=tenant_meta.connections(path,org)
    # A revoked/unlinked company must never display cached follower counts.
    if not connected:
        return {"accounts":[],"facebook":None,"instagram":None,"facebook_likes":None,
                "last_success_at":None,"last_attempt_at":None,"status":"not_connected"}
    return {"accounts":connected,"facebook":row[0] if row else None,
            "instagram":row[1] if row else None,"facebook_likes":row[5] if row else None,"last_success_at":row[2] if row else None,
            "last_attempt_at":row[3] if row else None,
            "status":row[4] if row else "pending"}

FOLLOWER_METRICS=(("facebook","Facebook followers"),
                  ("instagram","Instagram followers"),
                  ("facebook_likes","Facebook Page likes"))


def _record_first_baselines(path,org,counts,at):
    """A baseline is immutable after first capture unless a staff member resets it."""
    with closing(_db(path)) as db:
        with db:
            for network,_ in FOLLOWER_METRICS:
                number=counts.get(network)
                if type(number) is int and number>=0:
                    db.execute("""INSERT OR IGNORE INTO company_follower_baselines
                        (org_id,network,starting_count,started_at) VALUES (?,?,?,?)""",
                        (org,network,number,at))


def follower_growth(path,org):
    """Change since a real first count (or an explicitly reset baseline)."""
    current=connection_health(path,org)
    # Existing tenants may already have a successful cached count before this
    # feature was installed. Capture that count at first authorised report view.
    if current["status"]=="connected":
        _record_first_baselines(path,org,current,int(time.time()))
    with closing(_db(path)) as db:
        saved={network:(count,started) for network,count,started in db.execute(
            """SELECT network,starting_count,started_at FROM company_follower_baselines
               WHERE org_id=?""",(org,)).fetchall()}
    metrics=[]
    for network,label in FOLLOWER_METRICS:
        starting,started=saved.get(network,(None,None))
        count=current.get(network)
        count=count if type(count) is int and count>=0 else None
        new=count-starting if starting is not None and count is not None else None
        change_pct=round(100*new/starting,2) if new is not None and starting>0 else None
        metrics.append({"network":network,"label":label,"starting":starting,
            "current":count,"new":new,"growth_pct":change_pct,
            "started_at":started})
    return {"metrics":metrics,"last_success_at":current["last_success_at"],
            "status":current["status"]}


def reset_follower_baseline(path,org,network):
    """Start a new measurement period from a freshly synced visible count."""
    if network not in dict(FOLLOWER_METRICS):
        raise ValueError("Invalid follower metric")
    current=connection_health(path,org)
    count=current.get(network)
    if current["status"]!="connected" or type(count) is not int or count<0:
        raise ValueError("A connected social count is required to reset baseline")
    with closing(_db(path)) as db:
        with db:
            db.execute("""INSERT INTO company_follower_baselines
                (org_id,network,starting_count,started_at) VALUES (?,?,?,?)
                ON CONFLICT(org_id,network) DO UPDATE SET
                starting_count=excluded.starting_count,started_at=excluded.started_at""",
                (org,network,count,int(time.time())))
    return follower_growth(path,org)


def sync_org(path,org):
    """Poll a specific organisation. Do not log tokens, response payloads or URLs."""
    with closing(_db(path)) as db:
        row=db.execute("""SELECT page_id,instagram_id,encrypted_token
                FROM tenant_meta_connections WHERE organisation_id=?
                ORDER BY connected_at DESC LIMIT 1""",(org,)).fetchone()
    if not row:
        with closing(_db(path)) as db:
            with db:
                db.execute("""INSERT INTO company_social_counts(org_id,status,last_attempt_at)
                    VALUES (?,?,?) ON CONFLICT(org_id) DO UPDATE
                    SET status='not_connected',facebook_count=NULL,instagram_count=NULL,facebook_likes=NULL,
                    last_attempt_at=excluded.last_attempt_at""",(org,"not_connected",int(time.time())))
        return
    page_id,ig_id,ciphertext=row
    now=int(time.time())
    facebook=instagram=facebook_likes=None
    status="connected"
    try:
        token=tenant_meta.token_cipher().decrypt(ciphertext.encode()).decode()
        data=meta_connect.graph(str(page_id),{"fields":"followers_count,fan_count"},token)
        fb=data.get("followers_count")
        if fb is not None: facebook=int(fb)
        likes=data.get("fan_count")
        if likes is not None: facebook_likes=int(likes)
        if ig_id:
            ig=meta_connect.graph(str(ig_id),{"fields":"followers_count"},token)
            if ig.get("followers_count") is not None:instagram=int(ig["followers_count"])
        if facebook is None and instagram is None and facebook_likes is None:status="unavailable"
    except Exception:
        status="needs_attention"
    with closing(_db(path)) as db:
        with db:
            db.execute("""INSERT INTO company_social_counts
             (org_id,facebook_count,instagram_count,last_success_at,last_attempt_at,status,facebook_likes)
             VALUES (?,?,?,?,?,?,?)
             ON CONFLICT(org_id) DO UPDATE SET
               facebook_count=CASE WHEN excluded.status='connected' THEN excluded.facebook_count ELSE company_social_counts.facebook_count END,
               instagram_count=CASE WHEN excluded.status='connected' THEN excluded.instagram_count ELSE company_social_counts.instagram_count END,
               facebook_likes=CASE WHEN excluded.status='connected' THEN excluded.facebook_likes ELSE company_social_counts.facebook_likes END,
               last_success_at=CASE WHEN excluded.status='connected' THEN excluded.last_success_at ELSE company_social_counts.last_success_at END,
               last_attempt_at=excluded.last_attempt_at,status=excluded.status""",
               (org,facebook,instagram,now if status=="connected" else None,now,status,facebook_likes))
    if status=="connected":
        _record_first_baselines(path,org,{"facebook":facebook,
             "instagram":instagram,"facebook_likes":facebook_likes},now)
        import tenant_targets
        tenant_targets.after_sync(path,org,{"facebook":facebook,"instagram":instagram,"facebook_likes":facebook_likes})

def sync_interval():
    """Poll interval, permitting 5s only for explicitly enabled staging tests.

    Keep a >=15s minimum for normal environments to avoid accidental
    high-frequency requests across many customer accounts.
    """
    try:
        raw=int(os.getenv("SOCIAL_SYNC_INTERVAL_SECONDS","30"))
    except ValueError:
        raw=30
    fast_test=os.getenv("SOCIAL_FAST_POLL_TEST","").strip().lower()=="true"
    minimum=5 if fast_test and os.getenv("RAILWAY_ENVIRONMENT_NAME","").lower()=="staging" else 15
    return max(minimum,min(raw,300))


def poll_all(path):
    with closing(_db(path)) as db:
        orgs=[row[0] for row in db.execute("SELECT DISTINCT organisation_id FROM tenant_meta_connections").fetchall()]
    failures=0
    for org in orgs:
        sync_org(path,org)
        with closing(_db(path)) as db:
            row=db.execute("SELECT status FROM company_social_counts WHERE org_id=?",(org,)).fetchone()
        if row and row[0] in ("needs_attention","unavailable"):
            failures+=1
    return failures

def _serve_svg(handler,svg):
    handler.send_response(200)
    handler.send_header("Content-Type","image/svg+xml; charset=utf-8")
    handler.send_header("Cache-Control","private, no-store")
    handler.send_header("X-Content-Type-Options","nosniff")
    handler.send_header("Referrer-Policy","no-referrer")
    handler.send_header("Content-Security-Policy","default-src 'none'; style-src 'none'; sandbox")
    handler.send_header("Content-Length",str(len(svg)))
    handler.end_headers()
    handler.wfile.write(svg)


def handler_route(handler,path,method):
    parts=handler.path.split("?",1)[0].strip("/").split("/")
    # Public scan links use the same opaque, revocable TV token. Only a
    # published and enabled network may redirect. Never accept a URL parameter
    # as the redirect destination (open redirect protection).
    if len(parts)==3 and parts[0]=="q" and method=="GET":
        org=screen_org(path,parts[1])
        target=qr_target(get_config(path,org,True)["settings"],parts[2]) if org else None
        if not target:
            handler.json_response(404,{"error":"QR link unavailable"});return True
        record_qr_scan(path,org,parts[2],target)
        handler.send_response(302)
        handler.send_header("Location",target)
        handler.send_header("Cache-Control","no-store, private")
        handler.send_header("Referrer-Policy","no-referrer")
        handler.send_header("X-Content-Type-Options","nosniff")
        handler.end_headers()
        return True
    if len(parts)==5 and parts[:2]==["api","screens"] and parts[3]=="qr" and method=="GET":
        org=screen_org(path,parts[2])
        if not org:
            handler.json_response(404,{"error":"screen not found"});return True
        target=qr_target(get_config(path,org,True)["settings"],parts[4])
        if not target:
            handler.json_response(404,{"error":"QR code not available"});return True
        _serve_svg(handler,qr_svg(tracked_qr_url(parts[2],parts[4])))
        return True
    # Public display accesses ONLY opaque screen-key endpoints.
    if len(parts)==3 and parts[:2]==["api","screens"] and method=="GET":
        org=screen_org(path,parts[2])
        if not org:
            handler.json_response(404,{"error":"screen not found"});return True
        state=get_config(path,org,True)
        state["social"]=connection_health(path,org)
        import tenant_targets
        state["milestones"]=tenant_targets.events(path,org,state["settings"])
        # Public screen response must not list Page IDs or names beyond display config.
        state["social"].pop("accounts",None)
        handler.json_response(200,state)
        return True
    if len(parts)<4 or parts[:2]!=["api","organisations"] or parts[3]!="screen":
        return False
    org=parts[2]
    user=handler.current_user()
    if not user:
        handler.json_response(401,{"error":"sign in required"});return True
    role=tenant_meta.member_role(path,org,user["username"])
    if not role:
        handler.json_response(403,{"error":"not a member"});return True
    action=parts[4] if len(parts)>=5 else ""
    if method=="GET" and len(parts)==6 and action=="qr":
        target=qr_target(get_config(path,org)["settings"],parts[5])
        if not target:
            handler.json_response(404,{"error":"QR code not available"});return True
        _serve_svg(handler,qr_svg(target))
        return True
    if method=="GET" and action=="config":
        handler.json_response(200,get_config(path,org));return True
    if method=="GET" and action=="published":
        handler.json_response(200,get_config(path,org,True));return True
    if method=="GET" and action=="qr-stats":
        handler.json_response(200,qr_scan_report(path,org));return True
    if method=="GET" and action=="growth":
        handler.json_response(200,follower_growth(path,org));return True
    if method=="POST" and action=="growth" and len(parts)==6 and parts[5]=="reset":
        if role not in ("owner","manager") or not handler.same_origin():
            handler.json_response(403,{"error":"insufficient permissions"});return True
        try:
            body=handler.post_body(2000)
            payload=json.loads(body) if body is not None else {}
            if not isinstance(payload,dict) or set(payload)!={"network"}:
                raise ValueError("Invalid baseline reset")
            handler.json_response(200,reset_follower_baseline(path,org,payload["network"]))
        except (ValueError,TypeError,AttributeError):
            handler.json_response(400,{"error":"A connected count is required to reset baseline"})
        return True
    if method=="GET" and action=="social":
        handler.json_response(200,connection_health(path,org));return True
    if method=="GET" and action=="access":
        with closing(_db(path)) as db:
            exists=bool(db.execute("SELECT 1 FROM company_screen_keys WHERE org_id=?",(org,)).fetchone())
        handler.json_response(200,{"configured":exists,"can_rotate":role=="owner"});return True
    if method=="POST" and action in ("config","publish","rotate-key"):
        if role not in ("owner","manager") or (action=="rotate-key" and role!="owner") or not handler.same_origin():
            handler.json_response(403,{"error":"insufficient permissions"});return True
        try:
            if action=="config":
                body=handler.post_body(110000)
                if body is None:raise ValueError("Missing config")
                cfg=json.loads(body).get("settings")
                handler.json_response(200,{"version":save_config(path,org,cfg)})
            elif action=="publish":
                handler.json_response(200,{"version":publish(path,org)})
            else:
                raw=rotate_screen_key(path,org)
                # Show the generated token only once to the owner.
                handler.json_response(200,{"url":os.environ["PUBLIC_ORIGIN"].rstrip("/")+"/screen/"+raw})
        except (ValueError,TypeError,AttributeError):
            handler.json_response(400,{"error":"invalid configuration"})
        return True
    return False
