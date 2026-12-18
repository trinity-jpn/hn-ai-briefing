# HN AI, World & Japan Morning Briefing

Automated daily Hacker News briefing tailored for AI newcomers, featuring:
- **AI Briefing** (5–7 curated stories with `Hot Topic`, `Advanced`, `Beginner-Friendly`, `Rising`, plain-English summaries, HN community takeaways, and Jargon Busters)
- **World** (5–7 top international stories from RSS, in English) and **Japan** (5–7 top domestic NHK stories, written natively in Japanese)
- **Site-Wide `EN / 日本語` Toggle** with one-way native translation (`AI`, `World`, and `Weekly Conclusion` translated `EN → JA`; `Japan` translated `JA → EN`)
- **7-Day Date Switcher** + **Sunday Weekly Conclusion**
- **iOS-Style Web & PWA Reader** (`docs/index.html`) for PC and smartphone, plus native Antigravity side-pane UI (`digests/ios_briefing.html`)

---

## One-Time GitHub Pages Cloud Setup (Runs Daily at 7:30 AM `Asia/Tokyo`)

### 1. Get a Free Gemini API Key
1. Go to [Google AI Studio API Keys](https://aistudio.google.com/apikey) and sign in.
2. Click **Create API key** and copy it (never share it or commit it to files).

### 2. Upload This Folder to a Public GitHub Repository
Using **GitHub Desktop** (recommended on Windows):
1. Open [GitHub Desktop](https://desktop.github.com/) → **File → Add Local Repository** → select this `Newsletter` folder.
2. When prompted, click **create a repository** (make sure `.gitignore` is kept).
3. Click **Publish repository** and **uncheck** *"Keep this code private"* (GitHub Pages on the free plan requires a public repository; your API key stays private in GitHub Secrets).

*(Or via Git CLI: `git init && git add . && git commit -m "Initial briefing setup" && git branch -M main`, add your `origin`, and `git push -u origin main`.)*

### 3. Add `GEMINI_API_KEY` to GitHub Secrets
1. Open your repository on GitHub.com → **Settings → Secrets and variables → Actions**.
2. Click **New repository secret**:
   - **Name:** `GEMINI_API_KEY`
   - **Secret:** paste your Google AI Studio API key → **Add secret**.

### 4. Enable GitHub Pages (1 Toggle)
1. Go to **Settings → Pages**.
2. Under **Build and deployment → Source**, pick **Deploy from a branch**.
3. Set **Branch** to `main` and **Folder** to `/docs`, then click **Save**.
4. Within ~30 seconds, your live briefing URL appears at:
   `https://<your-username>.github.io/<repo-name>/`

### 5. Test & Add to Your Phone Home Screen
- **Run a manual test now:** On GitHub.com → **Actions → Daily HN Briefing → Run workflow** (you can also check *"Also synthesize Weekly Conclusion today"* to test the Sunday wrap-up).
- **iPhone (Safari):** Open your GitHub Pages URL → tap **Share → Add to Home Screen** for a full-screen iOS briefing app.
- **Android (Chrome):** Open the URL → tap **⋮ → Add to Home screen / Install app**.

---

## Cross-Device Auto-Sync (Optional — PC & Phone)

Keep your read/unread articles synced automatically between your PC and phone using a private GitHub Gist:

1. **Create a Gist-only GitHub Token:**
   - Go to [GitHub Fine-Grained Personal Access Tokens](https://github.com/settings/personal-access-tokens/new).
   - Under **Account permissions**, set **Gists** to **Read and write** (no repository access needed).
   - *(Alternatively, create a Classic token with only the `gist` scope.)*
2. **Connect Each Device:**
   - Open your GitHub Pages URL (`https://trinity-jpn.github.io/hn-ai-briefing/`) on your PC and phone.
   - Tap **Cloud Sync**, paste your token once, and tap **Connect & Sync**.
3. **Privacy Note:**
   - Your token stays strictly in each device's local browser storage (`localStorage`) and is never stored in the public repository.

---

## Local Commands (Optional)
```bash
pip install -r requirements.txt
python fetch_hn_ai.py --mode ai --out data/raw_candidates.json --history history.json --limit 25
python fetch_news_rss.py --mode world --out data/raw_world_candidates.json --history history.json --limit 25
python fetch_news_rss.py --mode japan --out data/raw_japan_candidates.json --history history.json --limit 25
python curate_with_gemini.py            # Add --skip-translation for fast local debugging without translations
python render_markdown.py && python render_markdown.py --world && python render_markdown.py --japan
python render_ui.py --read-state data/read_state.json --output digests/ios_briefing.html
python render_ui.py --standalone --read-state data/read_state.json --output docs/index.html
```
