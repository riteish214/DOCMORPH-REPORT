# 🚀 DocMorph PRO

DocMorph AI is a web-based AI-powered PDF toolkit that allows users to **generate, summarize, and transform documents** efficiently. It combines traditional PDF utilities with modern AI capabilities to streamline document workflows.

---

## ✨ Features

* 📄 **PDF Summarizer**
  Upload a PDF and get a concise AI-generated summary.

* ✍️ **AI PDF Generator**
  Generate structured PDFs from user prompts.

* 🔁 **Paraphrasing Tool**
  Rewrite text using AI directly in the app.

* 🧰 **PDF Utilities**

  * Merge PDFs
  * Split PDFs
  * (Planned) Compress PDFs

* ⚡ **Fast & Simple UI**
  Built with server-rendered templates for speed and simplicity.

---

## 🧱 Tech Stack

* **Backend:** Flask (Python)
* **Frontend:** HTML, CSS (Jinja Templates)
* **AI Integration:** OpenAI API
* **Deployment:** Render

---

## 📁 Project Structure

```
DocMorph/
│
├── attached_assets/     # Uploaded files / generated PDFs
├── static/              # CSS, JS, assets
├── templates/           # HTML templates (Jinja)
├── utils/               # Helper functions (PDF + AI logic)
│
├── app.py               # Main Flask application
├── requirements.txt     # Python dependencies
├── runtime.txt          # Python version (for deployment)
├── .gitignore
└── README.md
```

---

## ⚙️ Environment Variables

Create a `.env` file (or set in Render):

```
OPENAI_API_KEY=your_api_key
SESSION_SECRET=your_secret_key
```

---

## 🛠️ Installation & Setup

### 1️⃣ Clone the Repository

```bash
git clone https://github.com/your-username/docmorph-ai.git
cd docmorph-ai
```

---

### 2️⃣ Create Virtual Environment

```bash
python -m venv venv
source venv/bin/activate     # On Windows: venv\Scripts\activate
```

---

### 3️⃣ Install Dependencies

```bash
pip install -r requirements.txt
```

---

### 4️⃣ Run the Application

```bash
python app.py
```

App will run on:

```
http://localhost:5000
```

---

## 🚀 Deployment (Render)

* **Build Command:**

```
pip install -r requirements.txt
```

* **Start Command:**

```
python app.py
```

* Add environment variables in Render dashboard.

---

## 🔥 Usage

1. Open the web app
2. Upload or enter text
3. Choose a feature:

   * Summarize PDF
   * Generate PDF
   * Paraphrase text
4. Get AI-powered results instantly

---

## 🧠 Future Improvements

* 🖼️ Image tools (compress, filters, etc.)
* 📑 OCR for scanned PDFs
* 🌐 Multi-language support
* 🔐 User authentication
* 📂 Save & manage documents

---

## 🤝 Contributing

Contributions are welcome!
Feel free to fork this repo and submit a pull request.

---

## 📜 License

This project is licensed under the MIT License.

---

## 💡 Author

**Riteish**
GitHub: https://github.com/riteish214

---
