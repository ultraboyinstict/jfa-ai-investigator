J.F.A AI INVESTIGATOR — TERMUX STARTER
Creator: Irakoze Habimana Yannick

FILES
- index.html: responsive mobile-first interface
- app.py: Python/Flask backend and OpenRouter connection
- requirements.txt: Python dependencies

RUN IN TERMUX
1. Put these files in one folder on your phone.
2. Open Termux and move to that folder, for example:
   cd ~/JFA
3. Install dependencies:
   pkg update
   pkg install python
   pip install -r requirements.txt
4. Start the app:
   python app.py
5. When prompted, paste your OpenRouter key. Input is hidden.
6. Open Chrome and visit:
   http://127.0.0.1:5000

IMPORTANT
- Keep app.py and index.html in the same folder.
- The API key is held in server memory and is not written into HTML or SQLite.
- Do not share your key or leave your phone unlocked while the local server is running.
- Use a model slug that supports the modality you are sending. openrouter/free may route to models with varying capabilities.
- Image analysis and text-based PDF extraction are implemented.
- Audio and video upload controls are shown, but direct audio transcription/video processing are not implemented in this lightweight starter. Audio/video model support and payload formats vary; use pasted transcripts/notes in the AI assistant for now.
- Scanned PDFs without selectable text need OCR before upload.
- Legal Q&A only uses PDFs uploaded to this local library and cites the page labels extracted from them. It does not prove that the library is complete or current.
- The local SQLite database is not encrypted at rest. Use this only for low-risk testing data on your own device; do not store sensitive case information.
- This is a starter application, not a production security system. No remote hosting or multi-device access is configured.
