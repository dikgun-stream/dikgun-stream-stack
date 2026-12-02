// Squad-Stream.exe: Stream Dock "Open" action.
//
// Signals the named event awaited by squad_helper.py. A file write is kept as a
// fallback, but anti-malware on this machine blocks unsigned exes from writing
// to user data folders, while kernel event signalling is allowed.

using System;
using System.IO;
using System.Runtime.InteropServices;

public class SquadStreamLauncher
{
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern IntPtr CreateEventW(IntPtr attrs, bool manualReset, bool initialState, string name);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool SetEvent(IntPtr hEvent);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool CloseHandle(IntPtr h);

    private const string EventName = @"Local\SquadStreamTrigger";

    public static void Main()
    {
        string dir = "";
        try { dir = Path.GetDirectoryName(Environment.GetCommandLineArgs()[0]); } catch { }
        string dbg = (dir.Length > 0 ? dir : Path.GetTempPath()) + "\\squad-trigger-debug.txt";
        string result = "";
        try
        {
            IntPtr ev = CreateEventW(IntPtr.Zero, false, false, EventName);
            if (ev != IntPtr.Zero)
            {
                result = SetEvent(ev) ? "event signalled" : "SetEvent failed " + Marshal.GetLastWin32Error();
                CloseHandle(ev);
            }
            else result = "CreateEvent failed " + Marshal.GetLastWin32Error();
        }
        catch (Exception ex) { result = "event EXCEPTION " + ex.Message; }

        try
        {
            string stateDir = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "SquadStream");
            Directory.CreateDirectory(stateDir);
            File.WriteAllText(Path.Combine(stateDir, "trigger"), "toggle");
            result += "; file written";
        }
        catch (Exception ex) { result += "; file " + ex.GetType().Name; }

        try { File.WriteAllText(dbg, DateTime.Now.ToString("o") + " " + result); } catch { }
    }
}
