import os
import time
import ctypes
import webbrowser
import subprocess
from datetime import datetime
from pathlib import Path
from urllib.parse import quote_plus

import speech_recognition as sr
import pyttsx3
import pyautogui

ASSISTANT_NAME = "Sanjaybot"

recognizer = sr.Recognizer()
recognizer.energy_threshold = 300
recognizer.dynamic_energy_threshold = True
recognizer.pause_threshold = 0.7

speaker = pyttsx3.init()
speaker.setProperty("rate", 175)
speaker.setProperty("volume", 1.0)

APPS = {
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "paint": "mspaint.exe",
    "command prompt": "cmd.exe",
    "powershell": "powershell.exe",
    "task manager": "taskmgr.exe",
    "file explorer": "explorer.exe",
    "control panel": "control.exe",
    "settings": "ms-settings:",
}

FOLDERS = {
    "desktop": Path.home() / "Desktop",
    "documents": Path.home() / "Documents",
    "downloads": Path.home() / "Downloads",
    "pictures": Path.home() / "Pictures",
    "music folder": Path.home() / "Music",
    "videos": Path.home() / "Videos",
}

SITES = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "facebook": "https://www.facebook.com",
    "gmail": "https://mail.google.com",
    "chatgpt": "https://chatgpt.com",
    "github": "https://github.com",
}


def speak(message):
    print(f"{ASSISTANT_NAME}: {message}")
    speaker.say(message)
    speaker.runAndWait()


def listen():
    try:
        with sr.Microphone() as source:
            print("\nListening...")
            audio = recognizer.listen(source, timeout=6, phrase_time_limit=10)
        command = recognizer.recognize_google(audio, language="en-US").lower()
        print("You:", command)
        return command
    except sr.WaitTimeoutError:
        return ""
    except sr.UnknownValueError:
        print("I didn't catch that.")
        return ""
    except sr.RequestError as error:
        print("Speech recognition service error:", error)
        speak("Speech recognition is unavailable. Check your internet connection.")
        time.sleep(2)
        return ""
    except OSError as error:
        print("Microphone error:", error)
        speak("I cannot access the microphone. Check your Windows microphone settings.")
        time.sleep(2)
        return ""


def confirm_action(action):
    speak(f"Are you sure you want to {action}? Say yes to confirm.")
    answer = listen()
    if answer in {"yes", "yes please", "confirm", "do it"}:
        return True
    speak("Cancelled.")
    return False


def open_app(name):
    if name not in APPS:
        return False
    try:
        target = APPS[name]
        if target.startswith("ms-settings:"):
            os.startfile(target)
        else:
            subprocess.Popen([target], shell=False)
        speak(f"Opening {name}.")
    except Exception as error:
        print("Application launch error:", error)
        speak(f"I could not open {name}.")
    return True


def open_folder(name):
    if name not in FOLDERS:
        return False
    folder = FOLDERS[name]
    if folder.exists():
        os.startfile(str(folder))
        speak(f"Opening {name}.")
    else:
        speak(f"The {name} folder was not found.")
    return True


def open_site(name):
    if name not in SITES:
        return False
    webbrowser.open(SITES[name])
    speak(f"Opening {name}.")
    return True


def take_screenshot():
    folder = Path.home() / "Pictures" / "Screenshots"
    folder.mkdir(parents=True, exist_ok=True)
    filename = datetime.now().strftime("Screenshot_%Y%m%d_%H%M%S.png")
    pyautogui.screenshot().save(str(folder / filename))
    speak("Screenshot saved in your Pictures Screenshots folder.")


def process_command(command):
    if not command:
        return True

    if command in {"exit assistant", "stop listening", "goodbye", "quit assistant"}:
        speak("Goodbye. I am going to sleep.")
        return False

    if "hello" in command or "hey sanjaybot" in command:
        speak("Hello! I am ready to help you.")
        return True

    if "how are you" in command:
        speak("I am doing great. How can I help you?")
        return True

    if "what time" in command or "tell me the time" in command:
        speak("The time is " + datetime.now().strftime("%I:%M %p"))
        return True

    if "what date" in command or "today's date" in command or "todays date" in command:
        speak("Today is " + datetime.now().strftime("%A, %B %d, %Y"))
        return True

    for app in APPS:
        if command in {f"open {app}", app}:
            return open_app(app)

    for folder in FOLDERS:
        if command == f"open {folder}":
            return open_folder(folder)

    for site in SITES:
        if command in {f"open {site}", f"go to {site}"}:
            return open_site(site)

    if command.startswith("search google for "):
        query = command.removeprefix("search google for ").strip()
        webbrowser.open("https://www.google.com/search?q=" + quote_plus(query))
        speak(f"Searching Google for {query}.")
        return True

    if command.startswith("search youtube for "):
        query = command.removeprefix("search youtube for ").strip()
        webbrowser.open("https://www.youtube.com/results?search_query=" + quote_plus(query))
        speak(f"Searching YouTube for {query}.")
        return True

    if command.startswith("type "):
        text_to_type = command[5:].strip()
        pyautogui.write(text_to_type, interval=0.04)
        speak("Text typed.")
        return True

    keyboard_commands = {
        "press enter": ["enter"],
        "press escape": ["esc"],
        "press tab": ["tab"],
        "press space": ["space"],
        "copy": ["ctrl", "c"],
        "paste": ["ctrl", "v"],
        "cut": ["ctrl", "x"],
        "select all": ["ctrl", "a"],
        "undo": ["ctrl", "z"],
        "save": ["ctrl", "s"],
        "refresh": ["f5"],
        "new tab": ["ctrl", "t"],
        "close tab": ["ctrl", "w"],
        "switch window": ["alt", "tab"],
        "minimize window": ["win", "down"],
        "maximize window": ["win", "up"],
        "show desktop": ["win", "d"],
        "lock computer": ["win", "l"],
        "close window": ["alt", "f4"],
    }
    if command in keyboard_commands:
        pyautogui.hotkey(*keyboard_commands[command])
        speak("Done.")
        return True

    media_commands = {
        "play music": "playpause",
        "pause music": "playpause",
        "play pause": "playpause",
        "next song": "nexttrack",
        "previous song": "prevtrack",
    }
    if command in media_commands:
        pyautogui.press(media_commands[command])
        speak("Done.")
        return True

    if "volume up" in command or "increase volume" in command:
        pyautogui.press("volumeup", presses=5)
        speak("Increasing volume.")
        return True

    if "volume down" in command or "decrease volume" in command:
        pyautogui.press("volumedown", presses=5)
        speak("Decreasing volume.")
        return True

    if command in {"mute", "mute volume"}:
        pyautogui.press("volumemute")
        speak("Volume mute toggled.")
        return True

    if "take screenshot" in command or "capture screen" in command:
        take_screenshot()
        return True

    if command == "empty recycle bin":
        if confirm_action("empty the recycle bin"):
            subprocess.Popen([
                "powershell", "-NoProfile", "-Command",
                "Clear-RecycleBin -Force"
            ])
            speak("Recycle bin emptied.")
        return True

    if command in {"shutdown computer", "shut down computer", "turn off computer"}:
        if confirm_action("shut down the computer"):
            speak("Shutting down in thirty seconds. Say cancel shutdown to stop it.")
            subprocess.Popen(["shutdown", "/s", "/t", "30"])
        return True

    if command == "cancel shutdown":
        subprocess.Popen(["shutdown", "/a"])
        speak("Shutdown cancelled.")
        return True

    if command in {"restart computer", "reboot computer"}:
        if confirm_action("restart the computer"):
            speak("Restarting in thirty seconds.")
            subprocess.Popen(["shutdown", "/r", "/t", "30"])
        return True

    if command in {"sleep computer", "put computer to sleep"}:
        if confirm_action("put the computer to sleep"):
            speak("Going to sleep.")
            ctypes.windll.PowrProf.SetSuspendState(False, True, False)
        return True

    if command in {"help", "show commands", "what can you do"}:
        speak(
            "I can open applications, websites and folders; search Google and YouTube; "
            "type text; control volume and media; use keyboard shortcuts; take screenshots; "
            "and lock, sleep, restart or shut down your computer. Say stop listening to exit."
        )
        return True

    speak("Sorry, I did not understand that command.")
    return True


def main():
    print("=" * 48)
    print("       SANJAYBOT WINDOWS VOICE ASSISTANT")
    print("=" * 48)
    speak("Hello! Sanjaybot is starting.")

    try:
        with sr.Microphone() as source:
            print("Calibrating microphone. Please stay quiet...")
            recognizer.adjust_for_ambient_noise(source, duration=1)
    except Exception as error:
        print("Microphone initialization failed:", error)
        speak("I could not start the microphone. Please check the setup guide.")
        return

    speak("Voice commands are ready. I am listening.")
    while True:
        try:
            if not process_command(listen()):
                break
        except KeyboardInterrupt:
            speak("Goodbye.")
            break
        except Exception as error:
            print("Unexpected error:", error)
            speak("Something went wrong. I am still here.")
            time.sleep(1)


if __name__ == "__main__":
    main()
