<p align="center">
  <img src="roles/level_up.gif" width="180" alt="A white kitten in a red cape perks up as golden sparks flash around it">
</p>

# Knight Kitten

**Windows only** · Supports Windows 10 and 11.

**A little pixel knight for your Windows desktop.** Most adventures begin with a nap. This one ends with a crown, unless your knight decides to go back to bed first.

Knight Kitten lives above your open windows. Drag it to a quiet corner, give it a pat, or hide it until you want company again. The animated pet works offline. With an optional AI connection, it can also help you pick dinner, talk through a feeling, or get started on something you've been putting off.

## A five-chapter adventure

| 1. Fast asleep | 2. Wide awake | 3. Armed and ready | 4. In battle | 5. Crowned |
| :---: | :---: | :---: | :---: | :---: |
| ![Kitten asleep under a blue blanket](roles/one.gif) | ![Kitten sitting up in a red cape](roles/two.gif) | ![Kitten holding a sword and shield](roles/three.gif) | ![Kitten facing a purple bat](roles/four.gif) | ![Crowned kitten raising a sword](roles/five.gif) |

Each chapter lasts **1 to 3 minutes**. The kitten can advance one chapter at a time or jump back to an earlier one. Moving forward plays a five-second transformation. Going back is instant.

While the kitten sleeps, you can put on its nightcap, turn down the lights, or pet it for a shower of hearts. In later chapters, **Feeling sleepy...** has a 40% chance of appearing when a chapter begins. Click it to tuck the knight back into bed.

## Quick start

On Windows 10 or 11, install [Python](https://www.python.org/downloads/windows/) with Python added to `PATH`. Download and extract the repository, then double-click `install_dependencies.bat` once. Run `start_pet.bat` whenever you want to see the kitten.

Or run these commands from the project folder:

```powershell
python -m pip install -r requirements.txt
python desktop_pet.py
```

1. Choose **简体中文**, **English**, or **日本語** at startup. The app remembers your last selection.
2. Click **Summon Cat!!** to bring out the kitten. Drag the button or the kitten to reposition it.
3. Click **Hide Cat** or press `Esc` while the pet has focus to return to the summon button.
4. To quit completely, right-click the kitten and select **EXIT PET**.

## Chat with Cat

Open **Chat with Cat** to choose an activity. Each one starts with a few choices, so you can get going without composing a prompt.

<p align="center">
  <img src="docs/images/activities.png" width="500" alt="The companion panel with four activities to choose from">
</p>

### What to Eat

Pick a budget, a flavor, and what you're in the mood for. Here, a light meal for 20–50 yuan turns into a shrimp and avocado noodle salad. Tap **Another idea** to keep looking.

![Meal preferences on the left and a personalized noodle salad recommendation on the right](docs/images/food.png)

### How You Feel

Choose a feeling or put it into your own words. Ask for a little advice, or choose **Just listen** when you need room to talk.

![Mood and support choices alongside a conversation about taking a break](docs/images/mood.png)

### Start a Task

Even a single word like “presentation” is enough to start. The kitten suggests three small steps you can check off, make easier, or pause for later.

![A presentation task alongside a three-step checklist for starting the first slide](docs/images/tasks.png)

### Use Your Senses

Choose a sense and take one to five minutes away from the screen. In **Color Hunt**, you pick a color and look for five objects in different shades of it.

![Sight and duration options alongside a five-minute Color Hunt with an indoor alternative](docs/images/senses.png)

### Connect a model

Open **AI Settings** on the activity panel. Enter your provider's OpenAI-compatible **Chat Completions** base URL, the exact model ID, and your own API key. Use the base URL from the provider's documentation, without appending `/chat/completions`. Click **Save**, then start an activity.

No provider or model is preselected. When changing the endpoint, enter a key for the new service. Task plans and sensory activities require a model that can follow JSON formatting instructions. Your provider's usage limits and pricing apply.

Alternatively, set `AI_BASE_URL`, `AI_MODEL`, and `AI_API_KEY` together in your environment or a local `.env` file beside the script or EXE. Saved in-app connection settings take priority.

### Privacy

- The app sends your messages and relevant conversation context to the configured AI service. Use a trusted HTTPS endpoint. The provider's own data retention policy applies.
- The desktop app keeps chat history in memory. It saves food preferences, disliked recommendations, and task progress locally only when you opt in.
- Keys entered in the settings window are encrypted with Windows DPAPI for the current Windows user. Keep your key, local settings, and `.env` out of the repository.

## Build a portable EXE

After installing the dependencies, run `build_exe.bat`. PyInstaller bundles the app and its animations into `dist\SummonRelease\KnightKitten.exe`. The resulting EXE runs without a separate Python installation. Each user can configure their own AI connection.
