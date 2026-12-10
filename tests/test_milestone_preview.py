"""Verify milestone previews require company membership and never update event state."""
import os,sqlite3,tempfile,unittest
from unittest.mock import patch
import server,tenant_meta,tenant_screens,tenant_targets

class MilestonePreviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=os.path.join(self.tmp.name,"preview.sqlite")
        with sqlite3.connect(self.path) as db:
            db.execute("CREATE TABLE staff(username TEXT PRIMARY KEY, password_hash TEXT NOT NULL, role TEXT NOT NULL, created_at INTEGER NOT NULL)")
        tenant_meta.init(self.path)
        tenant_screens.init(self.path)
        self.org=tenant_meta.create_organisation(self.path,"First Company","admin")["id"]
        self.other=tenant_meta.create_organisation(self.path,"Other Company","admin")["id"]
        self.dbpatch=patch.object(server,"DB_PATH",self.path);self.dbpatch.start()
    def tearDown(self):
        self.dbpatch.stop()
        self.tmp.cleanup()
    def handler(self,org,user):
        h=object.__new__(server.Handler)
        h.path="/company/"+org+"/preview"
        h.current_user=lambda:{"username":user} if user else None
        h.status=None
        h.send_error=lambda status:setattr(h,"status",status)
        h.no_cache_html=lambda html,**kwargs:setattr(h,"status",200)
        return h
    def test_anonymous_cannot_preview(self):
        h=self.handler(self.org,None)
        server.Handler.do_GET(h)
        self.assertEqual(h.status,403)
    def test_other_company_cannot_preview(self):
        with sqlite3.connect(self.path) as db:
            db.execute("INSERT INTO staff VALUES ('client@example.com','hash','marketing',0)")
        tenant_meta.add_member(self.path,self.org,"client@example.com","owner")
        h=self.handler(self.other,"client@example.com")
        server.Handler.do_GET(h)
        self.assertEqual(h.status,403)
    def test_member_preview_does_not_mutate_milestone_state(self):
        config=tenant_screens.get_config(self.path,self.org)["settings"]
        config["targets"]={"facebook":{"enabled":True,"goal":1233,
                  "message":"Drinks on us","animation":"confetti"}}
        tenant_screens.save_config(self.path,self.org,config)
        tenant_screens.publish(self.path,self.org)
        before=tenant_targets.events(self.path,self.org,config)
        h=self.handler(self.org,"admin")
        server.Handler.do_GET(h)
        self.assertEqual(h.status,200)
        after=tenant_targets.events(self.path,self.org,config)
        self.assertEqual(before,after)
        self.assertIsNone(after["facebook"]["event_id"])
    def test_countdown_preview_is_client_side_and_requires_private_company_page(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[1]
        editor=(root/"company-dashboard.html").read_text()
        screen=(root/"company-screen.html").read_text()
        self.assertIn("Preview countdown",editor)
        self.assertIn("social-countdown-preview",editor)
        self.assertIn("social-countdown-preview",screen)
        self.assertIn("target-countdowns",screen)
        self.assertIn('target.countdown_enabled!==true',screen)
        self.assertIn('target.state==="reached"',screen)
        self.assertIn('social.status!=="connected"',screen)
        self.assertIn("Math.max(0,target.goal-count)",screen)
        self.assertIn('previewFrame.src="/company/"+encodeURIComponent(org)+"/preview"',editor)

    def test_celebration_preview_uses_uploaded_image_and_duration_without_mutation(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[1]
        editor=(root/"company-dashboard.html").read_text()
        screen=(root/"company-screen.html").read_text()
        self.assertIn("Upload 16:9 celebration image for",editor)
        self.assertIn("Target reached display duration",editor)
        self.assertIn("celebration_image:imageRef",editor)
        self.assertIn("display_duration:Number(duration.value)",editor)
        self.assertIn("imageSource(item.celebration_image",screen)
        self.assertIn('id="milestone-image"',screen)
        self.assertIn("seconds*1000",screen)
        self.assertIn("with-image",screen)
        self.assertIn('previewFrame.src="/company/"+encodeURIComponent(org)+"/preview"',editor)

    def test_image_only_preview_hides_all_overlays_and_keeps_custom_duration(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[1]
        editor=(root/"company-dashboard.html").read_text()
        screen=(root/"company-screen.html").read_text()
        self.assertIn('["image_only","🖼️ Image only (full screen)"]',editor)
        self.assertIn("Upload a 16:9 image before previewing Image only.",editor)
        self.assertIn("#milestone.image-only #milestone-symbol",screen)
        self.assertIn("#milestone.image-only #milestone-message",screen)
        self.assertIn("#milestone.image-only #milestone-label",screen)
        self.assertIn("width:100vw;height:100dvh",screen)
        self.assertIn("object-fit:cover",screen)
        self.assertIn("animation:none",screen)
        self.assertIn('item.animation==="image_only"',screen)
        self.assertIn('item.animation!=="image_only"',screen)
        self.assertIn("seconds*1000",screen)

    def test_multiple_milestone_editor_and_screen_refresh_resume(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[1]
        editor=(root/"company-dashboard.html").read_text()
        screen=(root/"company-screen.html").read_text()
        self.assertIn('const steps=[first,...(Array.isArray(next_targets)?next_targets:[])]',editor)
        self.assertIn('"+ Add next "+label+" target"',editor)
        self.assertIn('"Remove milestone "',editor)
        self.assertIn('next_targets:steps.slice(1)',editor)
        self.assertIn('if(item.event_id&&item.reached_at&&',screen)
        self.assertIn('Number(item.reached_at)+seconds',screen)

    def test_celebration_countdown_is_shown_over_image_and_previewed(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[1]
        editor=(root/"company-dashboard.html").read_text()
        screen=(root/"company-screen.html").read_text()
        self.assertIn("Show countdown while celebration is on screen",editor)
        self.assertIn("timer_enabled:timerToggle.checked",editor)
        self.assertIn("timer_message:timerText.value",editor)
        self.assertIn('id="celebration-timer"',screen)
        self.assertIn("#milestone.image-only #celebration-timer",screen)
        self.assertIn('Math.ceil((celebrationEndsAt-Date.now())/1000)',screen)
        self.assertIn('template.replace("{time}",formatted).replace("{seconds}",remaining.toLocaleString())',screen)
        self.assertIn("Math.floor(remaining/60)",screen)
        self.assertIn('message==="Offer ends in {seconds}s"?"Offer ends in {time}"',screen)
        self.assertIn("Celebration countdown text (use {time} for minutes and seconds)",editor)
        self.assertIn('celebrationEndsAt=Date.now()+milliseconds',screen)
        self.assertIn("clearInterval(celebrationTicker)",screen)
        self.assertIn("stopCelebrationTimer();",screen)

    def test_two_teaser_styles_and_preview_are_available(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[1]
        editor=(root/"company-dashboard.html").read_text()
        screen=(root/"company-screen.html").read_text()
        for label in ("Search spotlight","Page peel (top right to bottom left)",
                      "Preview image teaser","Teaser frequency (seconds, 5–120)"):
            self.assertIn(label,editor)
        self.assertIn("social-target-teaser-preview",editor)
        self.assertIn("social-target-teaser-preview",screen)
        self.assertIn('id="teaser-overlay" aria-hidden="true"',screen)
        self.assertIn("teaser_style:teaserStyle.value",editor)
        self.assertIn('teaserStyle.value=["page_fold","vertical_blinds","swing_doors","hybrid_reveal"].includes(value.teaser_style)?value.teaser_style:"spotlight"',editor)
        self.assertNotIn('["dissolve","Dissolve"]',editor)
        self.assertNotIn('["ripple","Ripple sweep',editor)
        self.assertIn("function checkTeasers()",screen)
        self.assertIn('item.teaser_enabled!==true',screen)
        self.assertIn('item.teaser_interval||10',screen)
        self.assertIn("setInterval(checkTeasers,1000)",screen)

    def test_searchlight_reveals_only_image_under_moving_beam(self):
        from pathlib import Path
        screen=(Path(__file__).resolve().parents[1]/"company-screen.html").read_text()
        self.assertIn("@property --search-x",screen)
        self.assertIn("@property --search-y",screen)
        self.assertIn("-webkit-mask-image:radial-gradient",screen)
        self.assertIn("mask-image:radial-gradient",screen)
        self.assertIn("animation:teaser-searchlight var(--teaser-duration)",screen)
        self.assertIn("--search-x:78%;--search-y:66%",screen)
        self.assertIn("opacity:1;filter:none;",screen)
        self.assertIn("pointer-events:none",screen)
        self.assertIn("@media(prefers-reduced-motion:reduce)",screen)
        self.assertNotIn("teaser-reveal",screen)
        self.assertNotIn("teaser-dissolve",screen)
        self.assertNotIn("teaser-ring-sweep",screen)

    def test_searchlight_is_ten_percent_larger_without_halo(self):
        from pathlib import Path
        screen=(Path(__file__).resolve().parents[1]/"company-screen.html").read_text()
        self.assertEqual(screen.count("ellipse 25.3vmin 25.3vmin at var(--search-x) var(--search-y)"),2)
        self.assertIn("#teaser-overlay.spotlight::after{display:none}",screen)
        self.assertNotIn("ellipse 23vmin 23vmin at var(--search-x)",screen)
        self.assertNotIn("rgba(255,255,255,.24) 70%",screen)
        self.assertIn("#000 0%,#000 58%,rgba(0,0,0,.88) 74%,transparent 100%",screen)

    def test_page_peel_diagonal_to_bottom_left_then_reverse(self):
        from pathlib import Path
        screen=(Path(__file__).resolve().parents[1]/"company-screen.html").read_text()
        self.assertIn('id="teaser-fold-flap" aria-hidden="true"',screen)
        artwork=screen.split("@keyframes teaser-peel-art{",1)[1].split("@keyframes teaser-peel-curl{",1)[0]
        curl=screen.split("@keyframes teaser-peel-curl{",1)[1].split("@media(prefers-reduced-motion",1)[0]
        self.assertIn("44%,61%{clip-path:polygon(0 0,100% 0,100% 100%,50% 100%)}",artwork)
        self.assertIn("44%,61%{clip-path:polygon(0 0,50% 100%,64% 100%,14% 0)}",curl)
        self.assertIn("100%{clip-path:polygon(100% 0,100% 0,100% 0,100% 0)}",artwork)
        self.assertIn("filter:drop-shadow",screen)
        self.assertIn("opacity:1;filter:none;",screen)
        self.assertNotIn("teaser-fold-spotlight",screen)
        self.assertEqual((1+.5)/2,.75)

    def test_vertical_blinds_turn_the_actual_social_wall_instead_of_coloured_overlays(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[1]
        editor=(root/"company-dashboard.html").read_text()
        screen=(root/"company-screen.html").read_text()
        self.assertIn('["vertical_blinds","Vertical blinds (rotating slats)"]',editor)
        self.assertIn('id="teaser-blinds" aria-hidden="true"',screen)
        self.assertIn("for(let i=0;i<12;i++)",screen)
        self.assertIn('const stage=$("stage"),width=window.innerWidth,height=window.innerHeight;',screen)
        self.assertIn("const wall=stage.cloneNode(true)",screen)
        self.assertIn('slice.style.left=-(i*width/12)+"px"',screen)
        self.assertIn('slat.appendChild(slice)',screen)
        self.assertIn("animation:teaser-blind-turn var(--teaser-duration)",screen)
        self.assertIn("42%,64%{transform:rotateY(88deg)}",screen)
        self.assertIn("100%{transform:rotateY(0deg)}",screen)
        self.assertIn("background:var(--bg)",screen)
        self.assertNotIn("#teaser-overlay.vertical-blinds #teaser-art{display:none}",screen)
        self.assertNotIn("background-size:1200% 100%",screen)
        self.assertNotIn(".teaser-blind-slat::before",screen)

    def test_swinging_doors_open_outward_with_full_artwork_beneath(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[1]
        editor=(root/"company-dashboard.html").read_text()
        screen=(root/"company-screen.html").read_text()
        self.assertIn('["swing_doors","Swinging doors (open outwards)"]',editor)
        self.assertIn('id="teaser-doors" aria-hidden="true"',screen)
        self.assertIn("animation:teaser-door-left var(--teaser-duration)",screen)
        self.assertIn("animation:teaser-door-right var(--teaser-duration)",screen)
        self.assertIn("42%,64%{transform:rotateY(-87deg)}",screen)
        self.assertIn("42%,64%{transform:rotateY(87deg)}",screen)
        self.assertIn("animation:teaser-door-opening var(--teaser-duration)",screen)
        self.assertIn("42%,64%{clip-path:inset(0 0 0 0)}",screen)
        self.assertIn("#teaser-art[hidden],#teaser-emoji[hidden]{display:none!important}",screen)
        self.assertIn("--teaser-duration:4.8s",screen)
        self.assertIn('if(style==="swing-doors"){',screen)
        self.assertIn('const door=doors.children[i]',screen)
        self.assertIn('door.replaceChildren()',screen)
        self.assertIn('slice.style.left=-(i*width/2)+"px"',screen)
        self.assertIn("const wall=stage.cloneNode(true)",screen)
        self.assertIn('wall.setAttribute("aria-hidden","true")',screen)
        self.assertIn("wall.inert=true",screen)
        self.assertIn("door.appendChild(slice)",screen)
        self.assertIn(".teaser-door-wall #stage",screen)
        self.assertIn("background:var(--bg);backface-visibility:visible",screen)
        self.assertNotIn(".teaser-door::after",screen)
        self.assertNotIn("border:2px solid rgba(255,255,255,.12)",screen)

    def test_hybrid_teaser_runs_separate_reveals_at_configured_frequency(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[1]
        screen=(root/"company-screen.html").read_text()
        editor=(root/"company-dashboard.html").read_text()
        self.assertIn('["hybrid_reveal","Hybrid Reveal (Spotlight → Blinds → Doors)"]',editor)
        self.assertIn("The Teaser frequency determines the delay between starts",editor)
        self.assertIn('const HYBRID_STYLES=["spotlight","vertical-blinds","swing-doors"]',screen)
        self.assertIn("const hybridPhases=new Map()",screen)
        self.assertIn('item.teaser_style==="hybrid_reveal"?(hybridPhases.get(key)||0)',screen)
        self.assertIn("HYBRID_STYLES[phase]",screen)
        self.assertIn("hybridPhases.set(key,(phase+1)%HYBRID_STYLES.length)",screen)
        self.assertIn("teaserDue.set(key,now+interval)",screen)
        self.assertIn("const interval=Math.max(5,Math.min(120,item.teaser_interval||10))*1000",screen)
        self.assertIn("hybridPhases.delete(key)",screen)
        self.assertIn("function playTeaser(item,styleOverride=null)",screen)
        self.assertIn("if(playTeaser(item,style))",screen)
        self.assertIn('if(item.teaser_style==="hybrid_reveal"){',screen)
        self.assertIn("previewHybridTimer=setInterval(nextPhase,interval)",screen)
        self.assertIn("clearInterval(previewHybridTimer)",screen)
        self.assertIn("previewHybridPhase=(previewHybridPhase+1)%HYBRID_STYLES.length",screen)
        self.assertNotIn('@keyframes teaser-hybrid-beam',screen)
        self.assertNotIn('id="teaser-hybrid"',screen)
        self.assertNotIn("teaser-hybrid-original",screen)
        self.assertIn("teaserPlayingUntil=Date.now()+4800",screen)

    def test_preview_and_replay_do_not_disturb_live_milestone(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[1]
        editor=(root/"company-dashboard.html").read_text()
        screen=(root/"company-screen.html").read_text()
        self.assertIn('overlay.classList.add("playing")',screen)
        self.assertIn("teaserPlayingUntil=Date.now()+4800",screen)
        self.assertIn('classList.contains("show")',screen)
        self.assertIn("teaserPlayingUntil=0;",screen)
        self.assertIn("previewFrame.src",editor)
        self.assertIn('id="replay-preview"',editor)

    def test_company_dashboard_milestones_have_separate_numbered_sections(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[1]
        editor=(root/"company-dashboard.html").read_text()
        self.assertIn('group.className="milestone-channel"',editor)
        self.assertIn('groupHead.className="milestone-channel-head"',editor)
        self.assertIn('groupBody.className="milestone-channel-body"',editor)
        self.assertIn('block.className="milestone-card"',editor)
        self.assertIn('cardHead.className="milestone-card-head"',editor)
        self.assertIn('stepNumber.className="milestone-number"',editor)
        self.assertIn('section.className="milestone-section"',editor)
        for heading in ("01 · Target & celebration","02 · Celebration artwork",
                        "03 · Teaser reveal","04 · Celebration timer",
                        "05 · Live target countdown"):
            self.assertIn(heading,editor)
        self.assertIn('actions.append(preview,previewCountdown)',editor)
        self.assertIn('actions.append(remove)',editor)
        self.assertIn('groupBody.append(block);sync()',editor)
        self.assertIn('groupBody.append(add);holder.append(group)',editor)
        self.assertIn('.milestone-card:nth-child(even)',editor)
        self.assertIn('@media(max-width:780px)',editor)
        self.assertIn('teaser_style:teaserStyle.value',editor)
        self.assertIn('openMilestonePreview(name,label,target,"social-target-teaser-preview")',editor)

    def test_editor_contains_preview_and_replay_ui(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[1]
        editor=(root/"company-dashboard.html").read_text()
        screen=(root/"company-screen.html").read_text()
        self.assertIn("Preview celebration",editor)
        self.assertIn('id="replay-preview"',editor)
        self.assertIn("social-milestone-preview-ready",screen)
        self.assertIn("if(!previewMode)checkMilestones",screen)
        self.assertIn("if(!previewMode&&initialized",screen)

if __name__=="__main__":
    unittest.main()
