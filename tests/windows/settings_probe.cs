// Compile with windows/App.cs and windows/ExplorerMenu.cs using /main:SettingsProbe.
// Run beside the two Explorer DLLs in a temporary directory without a modern identity package.
using System;
using System.IO;
using System.Runtime.InteropServices;
using Microsoft.Win32;
using ClearJPGHDR;

internal static class SettingsProbe {
    [DllImport("advapi32.dll")]
    private static extern int RegOverridePredefKey(IntPtr root, IntPtr key);
    private static readonly IntPtr CurrentUser = new IntPtr(unchecked((int)0x80000001));
    private static void Check(bool value, string reason) { if (!value) throw new Exception(reason); }

    private static void CheckReplacedFolder() {
        string root = Path.Combine(Path.GetTempPath(), "ClearJPGHDR-ScopeTest-" + Guid.NewGuid());
        string album = Path.Combine(root, "Album.jpg");
        Directory.CreateDirectory(album);
        try {
            string[] clicked = { album };
            Directory.Delete(album);
            File.WriteAllText(album, "replaced after the Explorer click");
            foreach (var action in ExplorerMenu.Commands) {
                if (action.Scope != SelectionScope.Folder && action.Scope != SelectionScope.Recursive) continue;
                string[] targets = App.ScopeTargets(action, clicked, true);
                Check(targets.Length == 1 && targets[0] == album, "replaced folder promoted to parent: " + action.Id);
            }
        } finally { Directory.Delete(root, true); }
    }

    private static void CheckMenus(bool hdr, bool focal, bool serial, int direct = 2) {
        using (var user = RegistryKey.OpenBaseKey(RegistryHive.CurrentUser, RegistryView.Registry64))
        {
        foreach (var action in ExplorerMenu.Commands) {
            bool wanted = action.Preference == "focal-stats" ? focal : (action.Preference == "clear-hdr" ? hdr : serial);
            int bit = action.Scope == SelectionScope.SelectedPhotos ? 1 : action.Scope == SelectionScope.Folder ? 2 : 4;
            foreach (var type in new[] { @"SystemFileAssociations\.jpg", @"SystemFileAssociations\.jpeg", "Directory", @"Directory\Background" })
                using (var verb = user.OpenSubKey(@"Software\Classes\" + type + @"\shell\" + action.Verb))
                    Check(wanted && (direct & bit) != 0 && !(action.Scope == SelectionScope.SelectedPhotos && type == @"Directory\Background") ?
                        verb != null && (string)verb.GetValue("ExplorerCommandHandler") == action.Clsid
                        && (string)verb.GetValue("MUIVerb") == action.Title.Replace("当前文件夹",
                            type == "Directory" ? "所选文件夹" : type == @"Directory\Background" ? "当前文件夹" : "所在文件夹")
                        : verb == null, type + "/" + action.Id);
            using (var com = user.OpenSubKey(@"Software\Classes\CLSID\" + action.Clsid + @"\InprocServer32"))
                Check((com != null) == wanted, action.Clsid);
        }
        foreach (var type in new[] { @"SystemFileAssociations\.jpg", "Directory", @"Directory\Background" })
            using (var more = user.OpenSubKey(@"Software\Classes\" + type + @"\shell\ClearJPGHDR.More")) {
                int applicable = type == @"Directory\Background" ? 6 : 7;
                bool wanted = (hdr || focal || serial) && (applicable & ~direct) != 0;
                Check(wanted ? more != null && (string)more.GetValue("MUIVerb") == "更多操作"
                    && (string)more.GetValue("Position") == "Bottom" && (string)more.GetValue("ExplorerCommandHandler") == ExplorerMenu.More.Clsid
                    : more == null, "More " + type);
            }
        }
    }

    [STAThread]
    public static void Main() {
        CheckReplacedFolder();
        if (Directory.Exists(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "modern")))
            throw new Exception("Use a temporary probe directory without a modern identity package.");
        string path = @"Software\ClearJPGHDR-SettingsTest-" + Guid.NewGuid();
        using (var realUser = RegistryKey.OpenBaseKey(RegistryHive.CurrentUser, RegistryView.Registry64))
        try {
            using (var test = realUser.CreateSubKey(path)) {
                Check(RegOverridePredefKey(CurrentUser, test.Handle.DangerousGetHandle()) == 0, "isolate HKCU");
                try {
                    ExplorerMenu.ApplyRegistration();
                    CheckMenus(true, true, true);
                    App.WriteOption("MenuEnabled", false);
                    ExplorerMenu.ApplyRegistration();
                    CheckMenus(false, false, false);
                    App.WriteOption("focal-stats", true);
                    ExplorerMenu.ApplyRegistration();
                    CheckMenus(false, true, false);
                    App.WriteOption("remove-body-serial", true);
                    ExplorerMenu.ApplyRegistration();
                    CheckMenus(false, true, true);
                    foreach (int mask in new[] { 0, 3, 6, 7 }) {
                        App.WriteOption("DirectSelectedPhotos", (mask & 1) != 0);
                        App.WriteOption("DirectFolder", (mask & 2) != 0);
                        App.WriteOption("DirectRecursive", (mask & 4) != 0);
                        ExplorerMenu.ApplyRegistration();
                        CheckMenus(false, true, true, mask);
                    }
                    ExplorerMenu.Uninstall();
                    CheckMenus(false, false, false);
                    Check(ExplorerMenu.Actions[1].Enabled && ExplorerMenu.Actions[2].Enabled, "retained preferences");
                } finally { Check(RegOverridePredefKey(CurrentUser, IntPtr.Zero) == 0, "restore HKCU"); }
            }
        } finally { realUser.DeleteSubKeyTree(path, false); }
        Console.WriteLine("PASS: default menus, 1.3 migration, independent verbs and COM registrations, uninstall");
    }
}
