# Host the dashboard on Streamlit Community Cloud

This is the simplest way to share the dashboard. The app builds its own data on first start, which takes a minute or two.

1. Push this repository to GitHub.
2. Sign in at [share.streamlit.io](https://share.streamlit.io) with GitHub and create an app.
3. Choose the repository and the `main` branch, and set the main file to `dashboard/app.py`.
4. In Advanced settings, choose Python 3.12, then deploy.

The app goes to sleep when nobody uses it. Anyone who can view it can wake it with the button on the page. Every push to `main` updates it.

**Keep it in the free offline mode if the app is public.** If you add `AGENT_MODEL` and an API key in the app's Secrets, every visitor's question is charged to your key. Restrict who can view the app first.

Supplier actions approved in the hosted app are not kept when it restarts.
