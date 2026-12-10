"""Phase 3 company TV publishing, account isolation and live follower tests."""
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import tenant_meta
import tenant_screens


class CompanyScreenTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.db=self.tmp.name+"/screens.sqlite"
        with sqlite3.connect(self.db) as db:
            db.execute("CREATE TABLE staff(username TEXT PRIMARY KEY,role TEXT)")
            db.execute("INSERT INTO staff VALUES ('bob','marketing')")
        self.env=patch.dict(os.environ,{"META_TOKEN_ENCRYPTION_KEY":"X"*48,
            "PUBLIC_ORIGIN":"https://staging.example.test"})
        self.env.start()
        tenant_meta.init(self.db)
        tenant_screens.init(self.db)
        self.second=tenant_meta.create_organisation(self.db,"Second Venue","admin")["id"]

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_sync_interval_staging_and_rate_limit_guard(self):
        with patch.dict(os.environ,{"SOCIAL_SYNC_INTERVAL_SECONDS":"5","SOCIAL_FAST_POLL_TEST":"true","RAILWAY_ENVIRONMENT_NAME":"staging"}):
            self.assertEqual(tenant_screens.sync_interval(),5)
        with patch.dict(os.environ,{"SOCIAL_SYNC_INTERVAL_SECONDS":"1","SOCIAL_FAST_POLL_TEST":"true","RAILWAY_ENVIRONMENT_NAME":"staging"}):
            self.assertEqual(tenant_screens.sync_interval(),5)
        with patch.dict(os.environ,{"SOCIAL_SYNC_INTERVAL_SECONDS":"5","SOCIAL_FAST_POLL_TEST":"true","RAILWAY_ENVIRONMENT_NAME":"production"}):
            self.assertEqual(tenant_screens.sync_interval(),15)
        with patch.dict(os.environ,{"SOCIAL_SYNC_INTERVAL_SECONDS":"5","SOCIAL_FAST_POLL_TEST":"false","RAILWAY_ENVIRONMENT_NAME":"staging"}):
            self.assertEqual(tenant_screens.sync_interval(),15)
        with patch.dict(os.environ,{"SOCIAL_SYNC_INTERVAL_SECONDS":"999"}):
            self.assertEqual(tenant_screens.sync_interval(),300)
        with patch.dict(os.environ,{"SOCIAL_SYNC_INTERVAL_SECONDS":"invalid"}):
            self.assertEqual(tenant_screens.sync_interval(),30)

    def test_custom_qr_captions_can_be_changed_or_hidden_independently(self):
        original=tenant_screens.get_config(self.db,"british-arena")["settings"]
        self.assertTrue(original["qr_facebook_show_label"])
        self.assertEqual(original["qr_facebook_label"],"Scan for Facebook")
        self.assertEqual(original["qr_instagram_label"],"Scan for Instagram")
        adjusted={**original,
            "qr_facebook_show_label":False,"qr_facebook_label":"",
            "qr_instagram_show_label":True,
            "qr_instagram_label":"Follow us on Instagram"}
        tenant_screens.save_config(self.db,"british-arena",adjusted)
        self.assertTrue(tenant_screens.get_config(self.db,"british-arena",True)
                        ["settings"]["qr_facebook_show_label"])
        tenant_screens.publish(self.db,"british-arena")
        actual=tenant_screens.get_config(self.db,"british-arena",True)["settings"]
        self.assertFalse(actual["qr_facebook_show_label"])
        self.assertEqual(actual["qr_facebook_label"],"")
        self.assertTrue(actual["qr_instagram_show_label"])
        self.assertEqual(actual["qr_instagram_label"],"Follow us on Instagram")
        other=tenant_screens.get_config(self.db,self.second,True)["settings"]
        self.assertEqual(other["qr_facebook_label"],"Scan for Facebook")
        self.assertTrue(other["qr_facebook_show_label"])
        for invalid in ({**original,"qr_facebook_label":"A"*101},
                        {**original,"qr_instagram_show_label":"false"},
                        {**original,"qr_facebook_label":""},
                        {**original,"qr_instagram_label":42}):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    tenant_screens.save_config(self.db,"british-arena",invalid)

    def test_qr_label_controls_are_present_in_editor_and_tv(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[1]
        editor=(root/"company-dashboard.html").read_text()
        screen=(root/"company-screen.html").read_text()
        for field in ("qr_facebook_label","qr_instagram_label",
                      "qr_facebook_show_label","qr_instagram_show_label"):
            self.assertIn(field,editor)
        self.assertIn('caption.hidden=!showLabel',screen)
        self.assertIn('caption.textContent=settings?.["qr_"+network+"_label"]',screen)
        self.assertIn('caption.textContent=$("qr_"+network+"_label").value.trim()',editor)

    def test_social_qr_codes_are_opt_in_and_tenant_scoped(self):
        first=tenant_screens.get_config(self.db,"british-arena")["settings"]
        updated={**first,"facebook_url":"https://www.facebook.com/sociallikes",
                 "qr_enabled":True,"qr_facebook":True,"qr_instagram":False,
                 "qr_position":"side","qr_size":240}
        tenant_screens.save_config(self.db,"british-arena",updated)
        self.assertIsNone(tenant_screens.qr_target(
            tenant_screens.get_config(self.db,"british-arena",True)["settings"],"facebook"))
        self.assertIsNone(tenant_screens.qr_target(
            tenant_screens.get_config(self.db,self.second,True)["settings"],"facebook"))
        self.assertEqual(tenant_screens.qr_target(
            tenant_screens.get_config(self.db,"british-arena")["settings"],"facebook"),
            "https://www.facebook.com/sociallikes")
        tenant_screens.publish(self.db,"british-arena")
        published=tenant_screens.get_config(self.db,"british-arena",True)["settings"]
        self.assertEqual(tenant_screens.qr_target(published,"facebook"),
                         "https://www.facebook.com/sociallikes")
        self.assertIsNone(tenant_screens.qr_target(published,"instagram"))
        svg=tenant_screens.qr_svg(tenant_screens.qr_target(published,"facebook"))
        self.assertIn(b"<svg",svg)
        self.assertIn(b"</svg>",svg)
        self.assertGreater(len(svg),250)

    def test_social_qr_invalid_urls_are_rejected(self):
        base=tenant_screens.get_config(self.db,"british-arena")["settings"]
        for link in ["javascript:alert(1)","http://facebook.com/test",
                     "https://facebook.com.evil.invalid/page",
                     "https://evil.invalid/", "https://user:pass@facebook.com/foo",
                     "https://facebook.com:444/test"]:
            with self.subTest(link=link):
                with self.assertRaises(ValueError):
                    tenant_screens.save_config(self.db,"british-arena",{
                        **base,"qr_enabled":True,"qr_facebook":True,
                        "qr_instagram":False,"facebook_url":link})
        with self.assertRaises(ValueError):
            tenant_screens.save_config(self.db,"british-arena",{
                **base,"qr_enabled":True,"qr_facebook":False,"qr_instagram":False})
        with self.assertRaises(ValueError):
            tenant_screens.save_config(self.db,"british-arena",{
                **base,"qr_enabled":True,"qr_facebook":True,
                "qr_instagram":False,"facebook_url":"https://www.facebook.com/test",
                "qr_size":1000})

    def test_qr_svg_routes_are_private_and_published_only(self):
        import io
        raw=tenant_screens.rotate_screen_key(self.db,"british-arena")
        other=tenant_screens.rotate_screen_key(self.db,self.second)
        class Handler:
            def __init__(self,url,username=None):
                self.path=url
                self.username=username
                self.response=None
                self.headers={}
                self.wfile=io.BytesIO()
            def current_user(self):
                return {"username":self.username} if self.username else None
            def json_response(self,status,body):self.response=(status,body)
            def send_response(self,status):self.response=(status,None)
            def send_header(self,key,value):self.headers[key]=value
            def end_headers(self):pass
        route=tenant_screens.handler_route
        public=Handler("/api/screens/"+raw+"/qr/facebook")
        self.assertTrue(route(public,self.db,"GET"))
        self.assertEqual(public.response[0],404)
        base=tenant_screens.get_config(self.db,"british-arena")["settings"]
        tenant_screens.save_config(self.db,"british-arena",{
            **base,"qr_enabled":True,"qr_facebook":True,"qr_instagram":False,
            "facebook_url":"https://facebook.com/sociallikes"})
        self.assertTrue(route(public,self.db,"GET"))
        self.assertEqual(public.response[0],404) # draft is not public
        tenant_screens.publish(self.db,"british-arena")
        public=Handler("/api/screens/"+raw+"/qr/facebook")
        self.assertTrue(route(public,self.db,"GET"))
        self.assertEqual(public.response[0],200)
        self.assertEqual(public.headers["Content-Type"],"image/svg+xml; charset=utf-8")
        self.assertIn(b"<svg",public.wfile.getvalue())
        wrong=Handler("/api/screens/"+other+"/qr/facebook")
        self.assertTrue(route(wrong,self.db,"GET"))
        self.assertEqual(wrong.response[0],404)
        viewer=Handler("/api/organisations/british-arena/screen/qr/facebook","nobody")
        self.assertTrue(route(viewer,self.db,"GET"))
        self.assertEqual(viewer.response[0],403)

    def test_published_qr_encodes_tracked_link_and_preserves_utm_redirect(self):
        import io
        from unittest.mock import patch
        token=tenant_screens.rotate_screen_key(self.db,"british-arena")
        destination=("https://www.facebook.com/BritishArena/?utm_source=Bar%20Screens"
                     "&utm_medium=QR%20Code&utm_campaign=Followers")
        cfg=tenant_screens.get_config(self.db,"british-arena")["settings"]
        tenant_screens.save_config(self.db,"british-arena",{
            **cfg,"qr_enabled":True,"qr_facebook":True,"qr_instagram":False,
            "facebook_url":destination})
        class Handler:
            def __init__(self,path):
                self.path=path;self.response=None;self.headers={};self.wfile=io.BytesIO()
            def json_response(self,status,payload):self.response=(status,payload)
            def send_response(self,status):self.response=(status,None)
            def send_header(self,k,v):self.headers[k]=v
            def end_headers(self):pass
            def current_user(self):return None
        route=tenant_screens.handler_route
        draft=Handler("/q/"+token+"/facebook")
        self.assertTrue(route(draft,self.db,"GET"))
        self.assertEqual(draft.response[0],404)
        tenant_screens.publish(self.db,"british-arena")
        qr=Handler("/api/screens/"+token+"/qr/facebook")
        with patch.object(tenant_screens,"qr_svg",wraps=tenant_screens.qr_svg) as svg:
            self.assertTrue(route(qr,self.db,"GET"))
            self.assertEqual(qr.response[0],200)
            self.assertEqual(svg.call_args.args[0],
                "https://staging.example.test/q/"+token+"/facebook")
        click=Handler("/q/"+token+"/facebook")
        self.assertTrue(route(click,self.db,"GET"))
        self.assertEqual(click.response[0],302)
        self.assertEqual(click.headers["Location"],destination)
        self.assertEqual(click.headers["Cache-Control"],"no-store, private")
        report=tenant_screens.qr_scan_report(self.db,"british-arena")
        self.assertEqual(report["totals"]["all"],1)
        self.assertEqual(report["totals"]["facebook"],1)
        self.assertEqual(report["campaigns"][0]["source"],"Bar Screens")
        self.assertEqual(report["campaigns"][0]["medium"],"QR Code")
        self.assertEqual(report["campaigns"][0]["campaign"],"Followers")
        self.assertEqual(tenant_screens.qr_scan_report(self.db,self.second)["totals"]["all"],0)
        click_again=Handler("/q/"+token+"/facebook")
        self.assertTrue(route(click_again,self.db,"GET"))
        self.assertEqual(tenant_screens.qr_scan_report(self.db,"british-arena")["totals"]["all"],2)
        other_token=tenant_screens.rotate_screen_key(self.db,self.second)
        self.assertEqual(route(Handler("/q/"+other_token+"/facebook"),self.db,"GET"),True)
        self.assertEqual(tenant_screens.qr_scan_report(self.db,self.second)["totals"]["all"],0)
        tenant_screens.rotate_screen_key(self.db,"british-arena")
        old=Handler("/q/"+token+"/facebook")
        self.assertTrue(route(old,self.db,"GET"))
        self.assertEqual(old.response[0],404)

    def test_qr_scan_report_is_member_only_and_preview_qr_does_not_track(self):
        import io
        class Handler:
            def __init__(self,path,user):
                self.path=path;self.user=user;self.response=None
                self.headers={};self.wfile=io.BytesIO()
            def current_user(self):
                return {"username":self.user} if self.user else None
            def json_response(self,status,payload):self.response=(status,payload)
            def send_response(self,status):self.response=(status,None)
            def send_header(self,k,v):self.headers[k]=v
            def end_headers(self):pass
        route=tenant_screens.handler_route
        denied=Handler("/api/organisations/british-arena/screen/qr-stats",None)
        self.assertTrue(route(denied,self.db,"GET"))
        self.assertEqual(denied.response[0],401)
        denied=Handler("/api/organisations/british-arena/screen/qr-stats","nobody")
        self.assertTrue(route(denied,self.db,"GET"))
        self.assertEqual(denied.response[0],403)
        member=Handler("/api/organisations/british-arena/screen/qr-stats","admin")
        self.assertTrue(route(member,self.db,"GET"))
        self.assertEqual(member.response[0],200)
        self.assertEqual(member.response[1]["totals"]["all"],0)
        base=tenant_screens.get_config(self.db,"british-arena")["settings"]
        tenant_screens.save_config(self.db,"british-arena",{
            **base,"qr_enabled":True,"qr_facebook":True,"qr_instagram":False,
            "facebook_url":"https://facebook.com/BritishArena?utm_campaign=Bar"})
        preview=Handler("/api/organisations/british-arena/screen/qr/facebook","admin")
        self.assertTrue(route(preview,self.db,"GET"))
        self.assertEqual(preview.response[0],200)
        self.assertEqual(tenant_screens.qr_scan_report(self.db,"british-arena")["totals"]["all"],0)

    def test_qr_scan_analytics_widget_is_present(self):
        from pathlib import Path
        editor=(Path(__file__).resolve().parents[1]/"company-dashboard.html").read_text()
        self.assertIn('id="qr-analytics-panel"',editor)
        self.assertIn('id="qr-scans-7"',editor)
        self.assertIn('id="qr-scans-30"',editor)
        self.assertIn('id="qr-campaign-rows"',editor)
        self.assertIn('async function refreshQrAnalytics()',editor)
        self.assertIn('await api(root+"/qr-stats")',editor)
        self.assertIn('await refreshQrAnalytics()',editor)

    def test_follower_growth_tracks_net_change_from_first_real_count(self):
        start={"status":"connected","facebook":500,"instagram":200,
               "facebook_likes":100,"last_success_at":1000}
        with patch.object(tenant_screens,"connection_health",return_value=start):
            first=tenant_screens.follower_growth(self.db,"british-arena")
        metrics={m["network"]:m for m in first["metrics"]}
        self.assertEqual(metrics["facebook"]["starting"],500)
        self.assertEqual(metrics["facebook"]["current"],500)
        self.assertEqual(metrics["facebook"]["new"],0)
        self.assertEqual(metrics["facebook"]["growth_pct"],0)
        current={**start,"facebook":610,"instagram":220,"facebook_likes":95}
        with patch.object(tenant_screens,"connection_health",return_value=current):
            updated=tenant_screens.follower_growth(self.db,"british-arena")
        metrics={m["network"]:m for m in updated["metrics"]}
        self.assertEqual(metrics["facebook"]["starting"],500)
        self.assertEqual(metrics["facebook"]["current"],610)
        self.assertEqual(metrics["facebook"]["new"],110)
        self.assertEqual(metrics["facebook"]["growth_pct"],22)
        self.assertEqual(metrics["instagram"]["growth_pct"],10)
        self.assertEqual(metrics["facebook_likes"]["new"],-5)
        self.assertEqual(metrics["facebook_likes"]["growth_pct"],-5)
        with patch.object(tenant_screens,"connection_health",return_value=current):
            other=tenant_screens.follower_growth(self.db,self.second)
        self.assertEqual({m["network"]:m for m in other["metrics"]}["facebook"]["starting"],610)
        with patch.object(tenant_screens,"connection_health",return_value=current):
            reset=tenant_screens.reset_follower_baseline(self.db,"british-arena","facebook")
        facebook={m["network"]:m for m in reset["metrics"]}["facebook"]
        self.assertEqual(facebook["starting"],610)
        self.assertEqual(facebook["new"],0)
        self.assertEqual(facebook["growth_pct"],0)

    def test_follower_growth_avoids_fabricated_counts_and_zero_denominator(self):
        disconnected={"status":"not_connected","facebook":None,"instagram":None,
                     "facebook_likes":None,"last_success_at":None}
        with patch.object(tenant_screens,"connection_health",return_value=disconnected):
            empty=tenant_screens.follower_growth(self.db,"british-arena")
            with self.assertRaises(ValueError):
                tenant_screens.reset_follower_baseline(self.db,"british-arena","facebook")
        self.assertTrue(all(m["starting"] is None and m["growth_pct"] is None
                            for m in empty["metrics"]))
        zero={**disconnected,"status":"connected","facebook":0}
        with patch.object(tenant_screens,"connection_health",return_value=zero):
            metrics=tenant_screens.follower_growth(self.db,"british-arena")
        fb={m["network"]:m for m in metrics["metrics"]}["facebook"]
        self.assertEqual(fb["starting"],0)
        self.assertIsNone(fb["growth_pct"])
        with patch.object(tenant_screens,"connection_health",return_value={
            **zero,"facebook":120}):
            later=tenant_screens.follower_growth(self.db,"british-arena")
        fb={m["network"]:m for m in later["metrics"]}["facebook"]
        self.assertEqual(fb["new"],120)
        self.assertIsNone(fb["growth_pct"])
        with self.assertRaises(ValueError):
            tenant_screens.reset_follower_baseline(self.db,"british-arena","unrecognised")

    def test_follower_growth_routes_require_membership_and_authorisation(self):
        class Handler:
            def __init__(self,user=None,origin=True,body=b'{"network":"facebook"}'):
                self.username=user;self.origin=origin;self.body=body;self.result=None
            def current_user(self):
                return {"username":self.username} if self.username else None
            def json_response(self,status,body):self.result=(status,body)
            def same_origin(self):return self.origin
            def post_body(self,limit):return self.body
        path="/api/organisations/british-arena/screen/growth"
        anon=Handler()
        # The routing handler reads self.path, exactly as the HTTP server does.
        anon.path=path
        self.assertTrue(tenant_screens.handler_route(anon,self.db,"GET"))
        self.assertEqual(anon.result[0],401)
        stranger=Handler("nobody");stranger.path=path
        self.assertTrue(tenant_screens.handler_route(stranger,self.db,"GET"))
        self.assertEqual(stranger.result[0],403)
        admin=Handler("admin");admin.path=path
        with patch.object(tenant_screens,"connection_health",return_value={
            "status":"connected","facebook":555,"instagram":None,
            "facebook_likes":None,"last_success_at":100}):
            self.assertTrue(tenant_screens.handler_route(admin,self.db,"GET"))
            self.assertEqual(admin.result[0],200)
            reset=Handler("admin",False);reset.path=path+"/reset"
            self.assertTrue(tenant_screens.handler_route(reset,self.db,"POST"))
            self.assertEqual(reset.result[0],403)
            reset.origin=True
            self.assertTrue(tenant_screens.handler_route(reset,self.db,"POST"))
            self.assertEqual(reset.result[0],200)
            self.assertEqual(reset.result[1]["metrics"][0]["starting"],555)
        invalid=Handler("admin");invalid.path=path+"/reset"
        invalid.body=b'{"network":"not-a-network"}'
        self.assertTrue(tenant_screens.handler_route(invalid,self.db,"POST"))
        self.assertEqual(invalid.result[0],400)

    def test_follower_growth_dashboard_contains_real_stats_controls(self):
        from pathlib import Path
        ui=(Path(__file__).resolve().parents[1]/"company-dashboard.html").read_text()
        self.assertIn('id="follower-growth-panel"',ui)
        self.assertIn('id="follower-growth-cards"',ui)
        self.assertIn('id="growth-refresh"',ui)
        self.assertIn('async function refreshFollowerGrowth()',ui)
        self.assertIn('await api(root+"/growth")',ui)
        self.assertIn('await api(root+"/growth/reset","POST"',ui)
        self.assertIn("metric.growth_pct",ui)
        self.assertIn("metric.starting",ui)
        self.assertIn("metric.current",ui)
        self.assertIn("metric.new",ui)
        self.assertIn("Reset starting count",ui)

    def test_font_sizes_default_and_independent_company_publishing(self):
        arena=tenant_screens.get_config(self.db,"british-arena")["settings"]
        self.assertEqual(arena["font_sizes"],{})
        chosen={"heading":130,"subtitle":80,"counts":150,"labels":90,
                "countdowns":120,"slide_title":105,"slide_text":75,
                "celebration":110,"footer":70}
        changed={**arena,"font_sizes":chosen}
        tenant_screens.save_config(self.db,"british-arena",changed)
        self.assertEqual(tenant_screens.get_config(self.db,"british-arena",True)
                         ["settings"]["font_sizes"],{})
        tenant_screens.publish(self.db,"british-arena")
        self.assertEqual(tenant_screens.get_config(self.db,"british-arena",True)
                         ["settings"]["font_sizes"],chosen)
        self.assertEqual(tenant_screens.get_config(self.db,self.second,True)
                         ["settings"]["font_sizes"],{})
        for invalid in ({"heading":0},{"counts":170},{"footer":True},
                        {"subtitle":89.9},{"not_a_font":120},[],None):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    tenant_screens.save_config(self.db,"british-arena",
                                               {**arena,"font_sizes":invalid})

    def test_editor_dom_helper_is_hoisted_before_font_controls_bind(self):
        # The reset-fonts handler executes at script initialization. A lexical
        # const $ declared afterwards causes a ReferenceError in Firefox.
        from pathlib import Path
        editor=(Path(__file__).resolve().parents[1]/"company-dashboard.html").read_text()
        self.assertIn("function $(id){return document.getElementById(id)}",editor)
        self.assertNotIn("const $=id=>document.getElementById(id)",editor)
        self.assertIn('$("reset-fonts").onclick',editor)

    def test_tv_autofit_and_all_text_sections_have_size_controls(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[1]
        screen=(root/"company-screen.html").read_text()
        dashboard=(root/"company-dashboard.html").read_text()
        for name in ("heading","subtitle","counts","labels","countdowns",
                     "slide_title","slide_text","celebration","footer"):
            self.assertIn(name,screen)
            self.assertIn(name,dashboard)
        self.assertIn("function fitStage()",screen)
        self.assertIn("stage.scrollHeight",screen)
        self.assertIn("stage.scrollWidth",screen)
        self.assertIn('window.addEventListener("resize"',screen)
        self.assertIn("function fitMilestoneText()",screen)
        self.assertIn("100dvh",screen)
        self.assertIn("open-layout-preview",dashboard)
        self.assertIn('"/company/"+encodeURIComponent(org)+"/preview"',dashboard)

    def test_distinct_company_settings_and_publishing(self):
        arena=tenant_screens.get_config(self.db,"british-arena")
        second=tenant_screens.get_config(self.db,self.second)
        self.assertEqual(arena["version"],0)
        self.assertEqual(second["settings"]["title"],arena["settings"]["title"])
        a={**arena["settings"],"title":"First Venue","accent":"#012345",
           "slides":[{"title":"Sponsor","description":"Test","image":"","duration":10}]}
        tenant_screens.save_config(self.db,"british-arena",a)
        self.assertEqual(tenant_screens.get_config(self.db,"british-arena",True)["settings"]["title"],
                         "My Social Wall")
        tenant_screens.publish(self.db,"british-arena")
        self.assertEqual(tenant_screens.get_config(self.db,"british-arena",True)["settings"]["title"],
                         "First Venue")
        self.assertEqual(tenant_screens.get_config(self.db,self.second,True)["settings"]["title"],
                         "My Social Wall")

    def test_invalid_settings_not_saved(self):
        original=tenant_screens.get_config(self.db,self.second)
        for config in ({"title":"Oops","injected":"leak"}, {"slides":[{}]*21},
                       {"accent":"expression(alert(1))"},
                       {"rotation_seconds":True}):
            with self.assertRaises(ValueError):
                tenant_screens.save_config(self.db,self.second,config)
        self.assertEqual(tenant_screens.get_config(self.db,self.second)["version"],original["version"])

    def test_private_screen_key_rotation(self):
        a=tenant_screens.rotate_screen_key(self.db,"british-arena")
        b=tenant_screens.rotate_screen_key(self.db,self.second)
        self.assertEqual(tenant_screens.screen_org(self.db,a),"british-arena")
        self.assertEqual(tenant_screens.screen_org(self.db,b),self.second)
        self.assertIsNone(tenant_screens.screen_org(self.db,"bad"))
        self.assertNotIn(a,open(self.db,"rb").read().decode("latin-1"))
        newer=tenant_screens.rotate_screen_key(self.db,"british-arena")
        self.assertIsNone(tenant_screens.screen_org(self.db,a))
        self.assertEqual(tenant_screens.screen_org(self.db,newer),"british-arena")
        self.assertEqual(tenant_screens.screen_org(self.db,b),self.second)

    def test_social_metric_visibility_is_company_scoped(self):
        first=tenant_screens.get_config(self.db,"british-arena")["settings"]
        self.assertTrue(first["show_facebook_followers"])
        self.assertTrue(first["show_instagram_followers"])
        self.assertFalse(first["show_facebook_likes"])
        custom={**first,"show_facebook_followers":False,
                "show_instagram_followers":False,"show_facebook_likes":True}
        tenant_screens.save_config(self.db,"british-arena",custom)
        self.assertTrue(tenant_screens.get_config(self.db,"british-arena",True)
                        ["settings"]["show_facebook_followers"])
        tenant_screens.publish(self.db,"british-arena")
        updated=tenant_screens.get_config(self.db,"british-arena",True)["settings"]
        other=tenant_screens.get_config(self.db,self.second,True)["settings"]
        self.assertFalse(updated["show_facebook_followers"])
        self.assertFalse(updated["show_instagram_followers"])
        self.assertTrue(updated["show_facebook_likes"])
        self.assertTrue(other["show_facebook_followers"])
        self.assertTrue(other["show_instagram_followers"])
        self.assertFalse(other["show_facebook_likes"])
        for invalid in ["yes",None,1,0]:
            with self.assertRaises(ValueError):
                tenant_screens.save_config(self.db,"british-arena",
                    {**first,"show_facebook_followers":invalid})

    def test_existing_social_count_schema_migrates_without_data_loss(self):
        with sqlite3.connect(self.db) as db:
            db.execute("INSERT INTO company_social_counts "
                       "(org_id,facebook_count,instagram_count,last_success_at,last_attempt_at,status) "
                       "VALUES (?,?,?,?,?,?)",
                       (self.second,17,None,123,123,"connected"))
            db.execute("ALTER TABLE company_social_counts RENAME TO existing_social_counts")
            db.execute("CREATE TABLE company_social_counts("
                       "org_id TEXT PRIMARY KEY,facebook_count INTEGER,instagram_count INTEGER,"
                       "last_success_at INTEGER,last_attempt_at INTEGER,status TEXT)")
            db.execute("INSERT INTO company_social_counts SELECT org_id,facebook_count,"
                       "instagram_count,last_success_at,last_attempt_at,status "
                       "FROM existing_social_counts")
            db.execute("DROP TABLE existing_social_counts")
        tenant_screens.init(self.db)
        with sqlite3.connect(self.db) as db:
            row=db.execute("SELECT facebook_count,facebook_likes FROM company_social_counts "
                           "WHERE org_id=?",(self.second,)).fetchone()
        self.assertEqual(row,(17,None))

    def test_follower_sync_scoped_by_organisation(self):
        tenant_meta.save_page(self.db,"british-arena","admin",{
            "id":"a-page","name":"First","access_token":"token-a","instagram_id":"ig-a"})
        tenant_meta.save_page(self.db,self.second,"admin",{
            "id":"b-page","name":"Second","access_token":"token-b"})
        seen=[]
        def fake_graph(path,fields,token):
            seen.append((path,token))
            result={"followers_count":{"a-page":120,"b-page":230,"ig-a":70}[path]}
            if path=="a-page":result["fan_count"]=119
            if path=="b-page":result["fan_count"]=215
            return result
        with patch.object(tenant_screens.meta_connect,"graph",side_effect=fake_graph):
            tenant_screens.poll_all(self.db)
        first=tenant_screens.connection_health(self.db,"british-arena")
        second=tenant_screens.connection_health(self.db,self.second)
        self.assertEqual(first["facebook"],120)
        self.assertEqual(first["facebook_likes"],119)
        self.assertEqual(second["facebook_likes"],215)
        self.assertEqual(first["instagram"],70)
        self.assertEqual(second["facebook"],230)
        self.assertIsNone(second["instagram"])
        self.assertIn(("a-page","token-a"),seen)
        self.assertIn(("b-page","token-b"),seen)
        self.assertNotIn("token-a",str(first))
        tenant_meta.disconnect(self.db,"british-arena","a-page")
        self.assertEqual(tenant_screens.connection_health(self.db,"british-arena")["status"],"not_connected")
        self.assertIsNone(tenant_screens.connection_health(self.db,"british-arena")["facebook"])

    def test_failed_sync_preserves_last_count_but_flags_reconnect(self):
        tenant_meta.save_page(self.db,self.second,"admin",{
            "id":"b-page","name":"Second","access_token":"token-b"})
        with patch.object(tenant_screens.meta_connect,"graph",return_value={"followers_count":44}):
            tenant_screens.sync_org(self.db,self.second)
        with patch.object(tenant_screens.meta_connect,"graph",side_effect=ValueError("bad token")):
            tenant_screens.sync_org(self.db,self.second)
        health=tenant_screens.connection_health(self.db,self.second)
        self.assertEqual(health["facebook"],44)
        self.assertEqual(health["status"],"needs_attention")

    def test_api_membership_and_screen_response(self):
        class Handler:
            def __init__(self,path,user=None,origin=True,body=None):
                self.path=path
                self.user=user
                self.origin=origin
                self.body=body
                self.result=None
            def current_user(self):return {"username":self.user} if self.user else None
            def same_origin(self):return self.origin
            def post_body(self,limit=0):return self.body
            def json_response(self,code,payload):self.result=(code,payload)
        route=tenant_screens.handler_route
        url="/api/organisations/"+self.second+"/screen/config"
        no_user=Handler(url)
        self.assertTrue(route(no_user,self.db,"GET"))
        self.assertEqual(no_user.result[0],401)
        unauthorized=Handler(url,"bob")
        self.assertTrue(route(unauthorized,self.db,"GET"))
        self.assertEqual(unauthorized.result[0],403)
        accepted=Handler(url,"admin")
        self.assertTrue(route(accepted,self.db,"GET"))
        self.assertEqual(accepted.result[0],200)
        post=Handler(url,"admin",origin=False,body=b'{"settings":{"title":"Evil"}}')
        self.assertTrue(route(post,self.db,"POST"))
        self.assertEqual(post.result[0],403)
        token=tenant_screens.rotate_screen_key(self.db,self.second)
        public=Handler("/api/screens/"+token)
        self.assertTrue(route(public,self.db,"GET"))
        self.assertEqual(public.result[0],200)
        self.assertNotIn("accounts",public.result[1]["social"])
        self.assertNotIn(self.second,str(public.result[1]))


if __name__=="__main__":
    unittest.main()
