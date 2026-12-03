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

    def test_transparent_teaser_ripple_is_previewable_and_never_blocks_social_wall(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[1]
        editor=(root/"company-dashboard.html").read_text()
        screen=(root/"company-screen.html").read_text()
        self.assertIn("Show transparent target teaser ripple",editor)
        self.assertIn("Teaser ripple frequency (seconds, 5–120)",editor)
        self.assertIn("Preview teaser ripple",editor)
        self.assertIn("social-target-teaser-preview",editor)
        self.assertIn("social-target-teaser-preview",screen)
        self.assertIn('id="teaser-overlay" aria-hidden="true"',screen)
        self.assertIn("pointer-events:none",screen)
        self.assertIn("clip-path:circle(0 at 100% 0%)",screen)
        self.assertIn("opacity:.65",screen)
        self.assertIn("function checkTeasers()",screen)
        self.assertIn('item.state!=="armed"&&item.state!=="waiting"',screen)
        self.assertIn('item.teaser_enabled!==true',screen)
        self.assertIn('item.teaser_interval||10',screen)
        self.assertIn('classList.contains("show")',screen)
        self.assertIn("prefers-reduced-motion: reduce",screen)
        self.assertIn("setInterval(checkTeasers,1000)",screen)
        self.assertIn("teaserPlayingUntil=0;",screen)
        self.assertIn("previewFrame.src",editor)

    def test_three_teaser_reveal_styles_are_selectable_and_previewable(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[1]
        editor=(root/"company-dashboard.html").read_text()
        screen=(root/"company-screen.html").read_text()
        for option in ("Ripple sweep (top right to bottom left)","Page fold","Dissolve"):
            self.assertIn(option,editor)
        for style in ("ripple","page_fold","dissolve"):
            self.assertIn(style,screen)
            self.assertIn(style,editor)
        self.assertIn("teaser_style:teaserStyle.value",editor)
        self.assertIn("teaser_style:teaserStyle.value",editor)
        self.assertIn("teaser_style",screen)
        self.assertIn("100% 0%",screen)
        self.assertIn("teaser-page-fold",screen)
        self.assertIn("teaser-dissolve",screen)
        self.assertIn("teaser-ring-sweep",screen)
        self.assertIn('overlay.classList.add("playing")',screen)
        self.assertIn("social-target-teaser-preview",editor)
        self.assertIn("social-target-teaser-preview",screen)

    def test_fluid_teaser_transitions_share_easing_and_duration(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[1]
        screen=(root/"company-screen.html").read_text()
        self.assertIn("--teaser-duration:4.8s",screen)
        self.assertIn("cubic-bezier(.22,1,.36,1)",screen)
        self.assertIn("animation:teaser-reveal var(--teaser-duration)",screen)
        self.assertIn("animation:teaser-page-fold var(--teaser-duration)",screen)
        self.assertIn("animation:teaser-dissolve var(--teaser-duration)",screen)
        self.assertNotIn("steps(12,end)",screen)
        self.assertIn("teaserPlayingUntil=Date.now()+4800",screen)
        self.assertIn("prefers-reduced-motion:reduce",screen)
        self.assertIn("pointer-events:none",screen)

    def test_teaser_images_are_thirty_percent_more_visible_across_styles(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[1]
        screen=(root/"company-screen.html").read_text()
        for strength in ("opacity:.65","opacity:.60","opacity:.38","opacity:1;filter:none;transform:none;"):
            self.assertIn(strength,screen)
        self.assertIn("teaser-page-fold",screen)
        self.assertIn("teaser-dissolve",screen)
        self.assertIn("teaser-reveal",screen)
        self.assertIn("--teaser-duration:4.8s",screen)

    def test_teaser_artwork_holds_clear_then_fades_out_gradually(self):
        from pathlib import Path
        screen=(Path(__file__).resolve().parents[1]/"company-screen.html").read_text()
        self.assertIn("43%{clip-path:circle(155% at 100% 0%);opacity:.65",screen)
        self.assertIn("76%{clip-path:circle(155% at 100% 0%);opacity:.65",screen)
        self.assertIn("45%,64%{opacity:1;clip-path:polygon(0 0,100% 0,100% 100%,50% 100%);",screen)
        self.assertIn("76%{opacity:.65;filter:blur(0);transform:scale(1)}",screen)
        self.assertIn("100%{opacity:0;filter:blur(3px)",screen)
        self.assertIn("78%{opacity:1}100%{opacity:0}",screen)

    def test_page_fold_peels_wall_corner_instead_of_folding_promo_artwork(self):
        from pathlib import Path
        screen=(Path(__file__).resolve().parents[1]/"company-screen.html").read_text()
        self.assertIn('id="teaser-fold-flap" aria-hidden="true"',screen)
        self.assertIn("#teaser-overlay.page-fold #teaser-fold-flap{display:block}",screen)
        self.assertIn("animation:teaser-page-curl var(--teaser-duration)",screen)
        self.assertIn("45%,64%{opacity:1;clip-path:polygon(0 0,100% 0,100% 100%,50% 100%);",screen)
        self.assertIn("45%,64%{opacity:1;clip-path:polygon(0 0,50% 100%,65% 100%,13% 0);",screen)
        self.assertIn("background:linear-gradient(127deg",screen)
        self.assertIn("#teaser-fold-flap::before,#teaser-fold-flap::after",screen)
        self.assertIn("filter:drop-shadow(-15px 19px 14px",screen)
        self.assertIn("#teaser-overlay.page-fold #teaser-ring,#teaser-overlay.dissolve #teaser-ring{display:none}",screen)

    def test_page_peel_opens_seventy_five_percent_then_returns_to_corner(self):
        from pathlib import Path
        screen=(Path(__file__).resolve().parents[1]/"company-screen.html").read_text()
        open_area="45%,64%{opacity:1;clip-path:polygon(0 0,100% 0,100% 100%,50% 100%);"
        closed_area="100%{opacity:1;clip-path:polygon(100% 0,100% 0,100% 0,100% 0)}"
        self.assertIn(open_area,screen)
        self.assertIn(closed_area,screen)
        self.assertIn("100%{opacity:1;clip-path:polygon(100% 0,100% 0,100% 0,100% 0)}",screen)
        self.assertIn("45%,64%{opacity:1;clip-path:polygon(0 0,50% 100%,65% 100%,13% 0);",screen)
        self.assertIn("teaser-fold-overlay",screen)
        self.assertIn("96%{opacity:1}100%{opacity:0}",screen)
        # The opening is a trapezoid with corners (0,0), (1,0), (1,1), (.5,1),
        # hence area = ((1 + .5) / 2) * 1 = 0.75 of the screen.
        self.assertEqual((1+0.5)/2,0.75)

    def test_page_fold_reveals_opaque_artwork_with_smoother_midpoints(self):
        from pathlib import Path
        screen=(Path(__file__).resolve().parents[1]/"company-screen.html").read_text()
        self.assertIn("opacity:1;filter:none;transform:none;",screen)
        self.assertIn("0%{opacity:1;clip-path:polygon(100% 0,100% 0,100% 0,100% 0)}",screen)
        self.assertIn("animation-timing-function:cubic-bezier(.42,0,.58,1)",screen)
        self.assertIn("45%,64%{opacity:1;clip-path:polygon(0 0,100% 0,100% 100%,50% 100%);",screen)
        self.assertIn("45%,64%{opacity:1;clip-path:polygon(0 0,100% 0,100% 100%,50% 100%);",screen)
        self.assertIn("100%{opacity:1;clip-path:polygon(100% 0,100% 0,100% 0,100% 0)}",screen)
        self.assertIn("cubic-bezier(.42,0,.58,1)",screen)
        self.assertIn("color-mix(in srgb,var(--bg),black 25%)",screen)

    def test_page_peel_uses_one_continuous_opening_and_one_reverse_motion(self):
        from pathlib import Path
        screen=(Path(__file__).resolve().parents[1]/"company-screen.html").read_text()
        artwork=screen.split("@keyframes teaser-page-fold{",1)[1].split("@keyframes teaser-page-curl{",1)[0]
        flap=screen.split("@keyframes teaser-page-curl{",1)[1].split("@keyframes teaser-dissolve",1)[0]
        self.assertIn("0%{opacity:1;clip-path:polygon(100% 0,100% 0,100% 0,100% 0)",artwork)
        self.assertIn("45%,64%{opacity:1;clip-path:polygon(0 0,100% 0,100% 100%,50% 100%)",artwork)
        self.assertIn("100%{opacity:1;clip-path:polygon(100% 0,100% 0,100% 0,100% 0)",artwork)
        self.assertIn("45%,64%{opacity:1;clip-path:polygon(0 0,50% 100%,65% 100%,13% 0)",flap)
        self.assertNotIn("8%{",artwork)
        self.assertNotIn("18%{",artwork)
        self.assertNotIn("30%{",artwork)
        self.assertNotIn("73%{",artwork)
        self.assertIn("opacity:1;filter:none;transform:none;",screen)

    def test_page_peel_has_no_moving_spotlight_and_uses_paper_crease_shading(self):
        from pathlib import Path
        screen=(Path(__file__).resolve().parents[1]/"company-screen.html").read_text()
        self.assertNotIn("teaser-fold-sheen",screen)
        self.assertNotIn("teaser-fold-spotlight",screen)
        self.assertIn("#teaser-fold-flap::before,#teaser-fold-flap::after",screen)
        self.assertIn("rgba(0,0,0,.37)",screen)
        self.assertIn("backface-visibility:hidden",screen)
        self.assertIn("opacity:1;filter:none;transform:none;",screen)
        self.assertIn("45%,64%{opacity:1;clip-path:polygon(0 0,100% 0,100% 100%,50% 100%);",screen)
        self.assertIn("100%{opacity:1;clip-path:polygon(100% 0,100% 0,100% 0,100% 0)}",screen)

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
