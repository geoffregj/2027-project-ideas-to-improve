PHOTOGRAM - folder layout
=========================

photogram/
  server2.py        the Python server (run this)
  web/
    page.html       main app page
    login.html      sign-in page
    base.css        shared styles
    page.css        app styles
    login.css       sign-in styles
    app.js          all the app's JavaScript

RULES
- Keep the web/ folder NEXT TO server2.py (same folder). Do not rename it.
- Run from inside the photogram folder:   python server2.py
- Your data (photogram_config.json, database, library) is created next to
  server2.py as before. To keep your existing library, copy your old
  photogram_config.json (and your old data folders) into this folder.
- Edit any file in web/ and just refresh the browser. No restart needed.
  Only server2.py changes need a restart.
- Hard-refresh the browser once after the first run (Ctrl+Shift+R).

FEED (new)
- The Feed tab is the home page: posts with several photos/videos (swipe carousel), songs (in-feed player), likes, comments and #hashtags.
- Stories bar: each admin's newest post plays automatically as a short clip (about 6 seconds).
  Admins can also use the ... menu on any post to "Feature in stories" (works for anyone's post).
  Stories last 48 hours; change it with "story_hours" in photogram_config.json.
- Post from the Feed box (uploads use the same resumable chunk system), or press "Post" in the player of any file you own.
- Deleting a post also deletes the files uploaded with it. Files shared from the library stay in the library.
- Feed photos are served as 1080 px previews (cached in data/previews) so the feed loads fast over Wi-Fi.
- Offline: the last feed is saved in the browser. The app and photos are cached too, but only over https or localhost
  (browsers disable service workers on plain http). Through your Cloudflare tunnel it works fully;
  over http://192.168.x.x you get the saved text feed only.
- Your existing library, users and database upgrade in place. New tables are added automatically.
