# Deck Redesigner

Upload a PDF or PPTX, say what you want, and an image model (via OpenRouter) either:

1. **Redesigns slides.** Do the whole deck in a new look, or pick one or a few slides and have them **match the rest of the deck**. Each redesigned slide comes back as a finished image. You get a PDF, an image-based PPTX, a ZIP of PNGs, and for PPTX input your original file with only the redesigned slides replaced (the others stay editable).
2. **Improves images.** A vision model reviews each slide, flags weak images or diagrams and suggests new visuals. You edit the prompts, generate options, pick one, and download the images or the original deck with them swapped in.

## Setup

```powershell
pip install -r requirements.txt
```

Copy `.env.example` to `.env` and add your key (`OPENROUTER_API_KEY=...`), or paste it into the app's sidebar and click **Save key to .env**.

Optionally upload up to 3 **inspiration images** after loading a deck; the model will make the redesign or the new images in a similar style.

## Run

```powershell
streamlit run app.py
```

## Notes

- PPTX input is rendered through PowerPoint (Windows), or LibreOffice if PowerPoint isn't installed.
- Models are set in `.env` (`IMAGE_MODEL`, `TEXT_MODEL`) and can be overridden in the sidebar.
- Redesigned slides are images, so their text can't be edited. Spend is taken from OpenRouter's reported usage cost.
