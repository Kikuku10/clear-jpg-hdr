using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Xml;
using System.Runtime.InteropServices;
using System.Text;
using Microsoft.Win32;

namespace ClearJPGHDR {
    internal enum SelectionScope { Legacy, SelectedPhotos, Folder, Recursive }

    internal sealed class MenuAction {
        public readonly string Id, Title, Clsid, Verb, Preference;
        public readonly SelectionScope Scope;
        public MenuAction(string id, string title, string clsid, string verb, string preference = null, SelectionScope scope = SelectionScope.Legacy) {
            Id = id; Title = title; Clsid = clsid; Verb = verb; Preference = preference ?? id;
            Scope = scope;
        }
        public bool Enabled {
            get { return App.ReadOption(Preference, App.ReadOption("MenuEnabled", true)); }
        }
        public string RegistryTitle(string type) {
            if (Scope != SelectionScope.Folder && Scope != SelectionScope.Recursive) return Title;
            if (type == @"Directory\Background") return Title;
            return Title.Replace("当前文件夹", type == "Directory" ? "所选文件夹" : "所在文件夹");
        }
    }

    internal static class ExplorerMenu {
        private const string State = @"Software\ClearJPGHDR\Explorer";
        private const string Classes = @"Software\Classes\";
        public static readonly MenuAction[] Actions = {
            new MenuAction("clear-hdr", "清除 JPG HDR 增益图", "{7FDE7152-B042-41B3-B928-54E52A324C91}", "ClearJPGHDR.RemoveGainMap"),
            new MenuAction("focal-stats", "统计焦距", "{9CD20018-BD08-439D-A0C1-1F9539473407}", "ClearJPGHDR.FocalStats"),
            new MenuAction("remove-body-serial", "去除机身序列号", "{70794007-3260-4BBD-B87C-63819EBD0DB1}", "ClearJPGHDR.RemoveBodySerial")
        };
        public static readonly MenuAction[] Commands = {
            new MenuAction("focal-stats-selected", "统计焦距（所选照片）", Actions[1].Clsid, Actions[1].Verb, "focal-stats", SelectionScope.SelectedPhotos),
            new MenuAction("clear-hdr-selected", "移除 HDR 增益图（所选照片）", Actions[0].Clsid, Actions[0].Verb, "clear-hdr", SelectionScope.SelectedPhotos),
            new MenuAction("remove-body-serial-selected", "移除机身序列号（所选照片）", Actions[2].Clsid, Actions[2].Verb, "remove-body-serial", SelectionScope.SelectedPhotos),
            new MenuAction("focal-stats-folder", "统计焦距（仅当前文件夹）", "{D9F3A8A9-03C7-4C21-A46B-6496061390C5}", "ClearJPGHDR.FocalFolder", "focal-stats", SelectionScope.Folder),
            new MenuAction("clear-hdr-folder", "移除 HDR 增益图（仅当前文件夹）", "{6403E9CF-FB0C-464C-9F27-E20B02242D64}", "ClearJPGHDR.HDRFolder", "clear-hdr", SelectionScope.Folder),
            new MenuAction("remove-body-serial-folder", "移除机身序列号（仅当前文件夹）", "{28F9C84F-2386-4AB4-B6D9-DEFAC44FBC73}", "ClearJPGHDR.SerialFolder", "remove-body-serial", SelectionScope.Folder),
            new MenuAction("focal-stats-recursive", "统计焦距（当前文件夹及子文件夹）", "{8492DAF4-70B3-4BA6-BB00-99751E52C073}", "ClearJPGHDR.FocalRecursive", "focal-stats", SelectionScope.Recursive),
            new MenuAction("clear-hdr-recursive", "移除 HDR 增益图（当前文件夹及子文件夹）", "{CE2A089B-00E7-4345-B98B-F11D80F53009}", "ClearJPGHDR.HDRRecursive", "clear-hdr", SelectionScope.Recursive),
            new MenuAction("remove-body-serial-recursive", "移除机身序列号（当前文件夹及子文件夹）", "{7BDA0EF7-C100-4871-8542-2DB6437A0FE9}", "ClearJPGHDR.SerialRecursive", "remove-body-serial", SelectionScope.Recursive)
        };
        internal static readonly MenuAction More = new MenuAction("more", "更多操作",
            "{3FF59214-797F-49A2-8050-9A3C8CDF4252}", "ClearJPGHDR.More");
        internal static string PlacementKey(SelectionScope scope) { return "Direct" + scope; }
        internal static bool IsDirect(SelectionScope scope) { return App.ReadOption(PlacementKey(scope), scope == SelectionScope.Folder); }
        private static bool AppliesTo(MenuAction action, string type) {
            return action.Scope != SelectionScope.SelectedPhotos || type != @"Directory\Background";
        }
        private static readonly string[] Types = { @"SystemFileAssociations\.jpg", @"SystemFileAssociations\.jpeg", "Directory", @"Directory\Background" };
        private static string Root { get { return AppDomain.CurrentDomain.BaseDirectory.TrimEnd(Path.DirectorySeparatorChar); } }
        [StructLayout(LayoutKind.Sequential)]
        private struct SystemInfo {
            public ushort Arch, Reserved; public uint PageSize;
            public IntPtr MinAddress, MaxAddress, CpuMask;
            public uint CpuCount, Type, AllocationGranularity; public ushort Level, Revision;
        }
        [DllImport("kernel32.dll")] private static extern void GetNativeSystemInfo(out SystemInfo info);
        [DllImport("kernel32.dll")] private static extern IntPtr GetCurrentProcess();
        [DllImport("kernel32.dll", SetLastError=true)] private static extern bool IsWow64Process2(IntPtr process, out ushort processMachine, out ushort nativeMachine);
        [DllImport("shell32.dll")] private static extern void SHChangeNotify(int change, uint flags, IntPtr item1, IntPtr item2);
        [DllImport("kernel32.dll", CharSet=CharSet.Unicode)]
        private static extern int GetPackagesByPackageFamily(string family, ref uint count, IntPtr names, ref uint chars, IntPtr buffer);
        private static string NativeArch() {
            // Under x64 emulation on ARM64, GetNativeSystemInfo reports AMD64.
            try {
                ushort processMachine, nativeMachine;
                if (IsWow64Process2(GetCurrentProcess(), out processMachine, out nativeMachine)) {
                    if (nativeMachine == 0xAA64) return "arm64";
                    if (nativeMachine == 0x8664) return "x64";
                }
            } catch (EntryPointNotFoundException) { /* earlier Windows 10 */ }
            SystemInfo info; GetNativeSystemInfo(out info);
            if (info.Arch == 12) return "arm64";
            if (info.Arch == 9) return "x64";
            throw new PlatformNotSupportedException("需要 64 位 Windows。");
        }
        private static string DllPath() { return Path.Combine(Root, "ExplorerMenu-" + NativeArch() + ".dll"); }
        private static RegistryKey HKCU() { return RegistryKey.OpenBaseKey(RegistryHive.CurrentUser, RegistryView.Registry64); }
        private static bool SamePath(object path, string other) {
            return String.Equals(path as string, other, StringComparison.OrdinalIgnoreCase);
        }
        private static bool PackagePresent(string family) {
            if (String.IsNullOrEmpty(family)) return false;
            uint count = 0, chars = 0;
            int result = GetPackagesByPackageFamily(family, ref count, IntPtr.Zero, ref chars, IntPtr.Zero);
            return (result == 0 || result == 122) && count > 0;
        }
        public static bool IsModernEnabled() {
            using (var user = HKCU())
            using (var state = user.OpenSubKey(State)) {
                return state != null && SamePath(state.GetValue("PackageRoot"), Root)
                       && SamePath(state.GetValue("PackageVersion"), ManifestVersion())
                       && PackagePresent(state.GetValue("PackageFamily") as string);
            }
        }
        // Inputs go through the child environment; the encoded PowerShell script is fixed.
        private static string PackageCommand(string script, string identity) {
            var start = new ProcessStartInfo(Path.Combine(Environment.SystemDirectory,
                @"WindowsPowerShell\v1.0\powershell.exe"), "-NoLogo -NoProfile -NonInteractive -EncodedCommand " +
                Convert.ToBase64String(Encoding.Unicode.GetBytes("$ErrorActionPreference='Stop';" + script)));
            start.UseShellExecute = false; start.CreateNoWindow = true;
            start.RedirectStandardOutput = true; start.RedirectStandardError = true;
            start.EnvironmentVariables["CLEARHDR_APPDIR"] = Root;
            start.EnvironmentVariables["CLEARHDR_IDENTITY"] = identity;
            using (var p = Process.Start(start)) {
                var output = p.StandardOutput.ReadToEndAsync();
                var error = p.StandardError.ReadToEndAsync();
                if (!p.WaitForExit(60000)) { p.Kill(); return ""; }
                System.Threading.Tasks.Task.WaitAll(output, error);
                string text = output.Result.Trim();
                return p.ExitCode == 0 ? text : "";
            }
        }
        private static string ManifestVersion() {
            string manifest = Path.Combine(Root, "modern", NativeArch(), "AppxManifest.xml");
            if (!File.Exists(manifest)) return "";
            var doc = new XmlDocument();
            doc.Load(manifest);
            return ((XmlElement)doc.GetElementsByTagName("Identity")[0]).GetAttribute("Version");
        }
        private static void TryRegisterModern(RegistryKey state) {
            if (Environment.OSVersion.Version.Build < 22000) return;
            string version = ManifestVersion();
            if (version.Length == 0 || (SamePath(state.GetValue("PackageRoot"), Root)
                && SamePath(state.GetValue("PackageVersion"), version)
                && PackagePresent(state.GetValue("PackageFamily") as string))) return;
            string dir = Path.Combine(Root, "modern", NativeArch());
            string signed = Path.Combine(dir, "identity.signed.msix");
            string manifest = Path.Combine(dir, "AppxManifest.xml");
            string command, identity;
            if (File.Exists(signed)) {
                command = "Add-AppxPackage -Path $env:CLEARHDR_IDENTITY -ExternalLocation $env:CLEARHDR_APPDIR;";
                identity = signed;
            } else {
                using (var machine = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, RegistryView.Registry64))
                using (var dev = machine.OpenSubKey(@"SOFTWARE\Microsoft\Windows\CurrentVersion\AppModelUnlock")) {
                    if (dev == null || (int)dev.GetValue("AllowDevelopmentWithoutDevLicense", 0) != 1 || !File.Exists(manifest)) return;
                }
                command = "Add-AppxPackage -Register $env:CLEARHDR_IDENTITY -ExternalLocation $env:CLEARHDR_APPDIR;";
                identity = manifest;
            }
            string family = PackageCommand(command + "(Get-AppxPackage -Name Kikuku10.ClearJPGHDR | Where-Object { $_.Publisher -eq 'CN=Kikuku10' }).PackageFamilyName", identity);
            if (family.StartsWith("Kikuku10.ClearJPGHDR_", StringComparison.OrdinalIgnoreCase) && PackagePresent(family)) {
                state.SetValue("PackageRoot", Root);
                state.SetValue("PackageFamily", family);
                state.SetValue("PackageVersion", version);
            }
        }
        public static void ApplyRegistration(bool uninstall = false) {
            using (var user = HKCU())
            using (var state = user.CreateSubKey(State)) {
                string dll = DllPath();
                bool any = !uninstall && Actions.Any(a => a.Enabled);
                if (uninstall && state.GetValue("MenuRoot") != null && !SamePath(state.GetValue("MenuRoot"), Root)) return;
                if (any && !File.Exists(dll)) throw new FileNotFoundException("找不到资源管理器扩展。", dll);
                var overflow = Commands.Where(a => a.Enabled && !IsDirect(a.Scope)).ToArray();
                foreach (var action in Commands.Concat(new[] { More })) {
                    string comKey = Classes + @"CLSID\" + action.Clsid;
                    string verb = @"\shell\" + action.Verb;
                    if (!uninstall && (action == More ? overflow.Length > 0 : action.Enabled)) {
                        using (var key = user.CreateSubKey(comKey + @"\InprocServer32")) {
                            key.SetValue(null, dll);
                            key.SetValue("ThreadingModel", "Apartment");
                        }
                        foreach (var type in Types) {
                            bool visible = action == More ? overflow.Any(a => AppliesTo(a, type))
                                : IsDirect(action.Scope) && AppliesTo(action, type);
                            if (!visible) {
                                user.DeleteSubKeyTree(Classes + type + verb, false);
                                continue;
                            }
                            using (var key = user.CreateSubKey(Classes + type + verb)) {
                                key.SetValue("MUIVerb", action.RegistryTitle(type));
                                key.SetValue("ExplorerCommandHandler", action.Clsid);
                                key.SetValue("MultiSelectModel", "Player");
                                key.SetValue("Icon", "\"" + Path.Combine(Root, "ClearJPGHDR.exe") + "\",0");
                                if (action == More) key.SetValue("Position", "Bottom");
                            }
                        }
                    } else {
                        // A newer installation may now own this handler.
                        using (var key = user.OpenSubKey(comKey + @"\InprocServer32"))
                            if (key != null && !SamePath(key.GetValue(null), dll)) continue;
                        foreach (var type in Types) user.DeleteSubKeyTree(Classes + type + verb, false);
                        user.DeleteSubKeyTree(comKey, false);
                    }
                }
                state.SetValue("Enabled", any ? 1 : 0, RegistryValueKind.DWord);
                if (any) {
                    state.SetValue("MenuRoot", Root);
                    TryRegisterModern(state);
                }
            }
            SHChangeNotify(0x08000000, 0, IntPtr.Zero, IntPtr.Zero);
        }
        public static void Uninstall() {
            ApplyRegistration(true);
            using (var user = HKCU())
            using (var state = user.OpenSubKey(State, true)) {
                if (state == null || !SamePath(state.GetValue("PackageRoot"), Root)) return;
                string family = state.GetValue("PackageFamily") as string;
                if (PackagePresent(family)) {
                    PackageCommand("Get-AppxPackage -Name Kikuku10.ClearJPGHDR | Where-Object { $_.Publisher -eq 'CN=Kikuku10' -and $_.PackageFamilyName -eq $env:CLEARHDR_IDENTITY } | Remove-AppxPackage", family);
                    if (PackagePresent(family)) throw new IOException("无法移除已注册的 Windows 右键菜单包。");
                }
                state.DeleteValue("PackageRoot", false); state.DeleteValue("PackageFamily", false);
                state.DeleteValue("PackageVersion", false);
            }
        }
    }
}
