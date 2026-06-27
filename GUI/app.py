import tkinter as tk
from tkinter import ttk
from GUI.video_frame import VideoFrame
from GUI.compare_frame import CompareFrame


class App(tk.Tk):

    def __init__(self):
        super().__init__()

        self.title("UTSID")
        self.geometry('800x440+0+0')
        self.resizable(False, False)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # VideoFrame runs in the background (camera + LED state) — not shown in UI
        self._video_frame = VideoFrame(self)

        notebook = ttk.Notebook(self)
        notebook.grid(row=0, column=0, sticky="nsew")

        s = ttk.Style()
        s.configure('Frame1.TFrame', background='black')

        tab = CompareFrame(notebook, 'Frame1.TFrame', self._video_frame)
        notebook.add(tab, text="Capture & Compare")


if __name__ == "__main__":
    app = App()
    app.mainloop()
