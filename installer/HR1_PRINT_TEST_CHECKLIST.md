# HR1 real-printer test (about 30 minutes)

On HR1 (the PC with the USB printer):
1. Run `DigiPrint-Host-Setup-1.0.0.exe`. Leave **Privacy** ticked (recommended). Finish -> Host opens.
2. Host panel > **Dashboard**: Sleep and USB Suspend should be OK. If not, press **Fix automatically** (Administrator).
3. **Settings & Queues** > pick your real printer > **Create Color + Grayscale queues**. Both queues must say *Ready*.
4. Create the login (username + password) in Settings. Turn **Dry-Run OFF** only for the real test.
5. Press **Test queue** for Color and for B&W. A test page must come out of the printer.

On a user PC:
6. Run `DigiPrint-Client-Setup-1.0.0.exe`, enter HR1's IP, username, password -> **Test Connection** (3 x Passed) -> **Save**.
7. Right-click a PDF > **Send to > DigiPrint**. Check: preview, colour dot on colour pages, ink tip.
8. Print 1 page B&W, then a 2-page PDF where page 2 has colour. Colour page must print in colour, B&W page in grey.
9. Print a Word file, an Excel file, a JPG and a Bangla .docx. The fonts must look the same as on the user's PC
   (Office files use the fonts installed on HR1; if a font is missing the Host panel shows a notice. Send a PDF to be exact).
10. Check: Host panel > Audit Logs shows jobs with filenames as [REDACTED]; no files left in `C:\ProgramData\DigiPrint-Host\temp`.

Write down anything that looks wrong (photo of the print + the Host panel) and use **Feedback & Support > Report a problem**.
