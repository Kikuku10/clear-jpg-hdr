using Microsoft.Win32;
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;

namespace ClearJPGHDR
{
    internal static class App
    {
        internal const string Title = "清除JPG HDR小工具";
        internal const string Preferences = @"HKEY_CURRENT_USER\Software\ClearJPGHDR";

        internal static bool ReadOption(string name, bool fallback)
        {
            return Convert.ToInt32(Registry.GetValue(Preferences, name, fallback ? 1 : 0) ?? (fallback ? 1 : 0)) != 0;
        }

        internal static void WriteOption(string name, bool value)
        {
            Registry.SetValue(Preferences, name, value ? 1 : 0, RegistryValueKind.DWord);
        }

        [STAThread]
        private static int Main(string[] args)
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            bool installer = args.Length == 1 && (args[0] == "--register" || args[0] == "--unregister");
            try
            {
                if (installer)
                {
                    if (args[0] == "--register") ExplorerMenu.ApplyRegistration();
                    else ExplorerMenu.Uninstall();
                    return 0;
                }
                if (args.Length == 0)
                {
                    Application.Run(new SettingsWindow());
                    return 0;
                }
                MenuAction action = ExplorerMenu.Actions[0];  // Requests from older Explorer instances clear HDR.
                if (args.Length >= 2 && args[0] == "--action")
                {
                    action = ExplorerMenu.Commands.Concat(ExplorerMenu.Actions).FirstOrDefault(a => a.Id == args[1]);
                    if (action == null) throw new ArgumentException("无法识别所选操作。");
                    args = args.Skip(2).ToArray();
                }
                else if (args[0] == "--focal-stats") {
                    action = ExplorerMenu.Actions[1];
                    args = args.Skip(1).ToArray();
                    if (args.Length > 0 && args[0] != "--selection" && args[0] != "--process")
                        args = new[] { "--process" }.Concat(args).ToArray();
                }
                string[] paths;
                bool resolved = args.Length >= 2 && (args[0] == "--targets" || args[0] == "--target-selection");
                if (resolved && action.Scope == SelectionScope.Legacy)
                    throw new ArgumentException("已确定范围的请求必须指定照片或文件夹操作。");
                if (args.Length >= 2 && (args[0] == "--process" || args[0] == "--targets"))
                    paths = args.Skip(1).ToArray();
                else if (args.Length == 2 && (args[0] == "--selection" || args[0] == "--target-selection"))
                    paths = ReadSelection(args[1]);
                else
                    throw new ArgumentException("请选择要处理的 JPG 图片或文件夹。");
                if (!action.Enabled) return 0;
                paths = ScopeTargets(action, paths, resolved);
                Report report;
                using (var window = new ProgressWindow(action))
                    report = window.ProcessSelection(paths);
                bool failed = report.failed.Length != 0;
                if (action.Preference == "focal-stats")
                    ShowStatistics(report);
                else
                    MessageBox.Show(report.message, report.title, MessageBoxButtons.OK,
                        failed ? MessageBoxIcon.Warning : MessageBoxIcon.Information);
                return failed ? 1 : 0;
            }
            catch (Exception e)
            {
                if (!installer)
                    MessageBox.Show(e.Message, Title, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return 1;
            }
        }

        private static bool IsJpegPath(string path)
        {
            string ext = Path.GetExtension(path);
            return String.Equals(ext, ".jpg", StringComparison.OrdinalIgnoreCase) || String.Equals(ext, ".jpeg", StringComparison.OrdinalIgnoreCase);
        }

        internal static string[] ScopeTargets(MenuAction action, string[] paths, bool resolved)
        {
            // Older focal menus sent a raw Explorer selection. New menus send already-typed targets.
            if (!resolved && action.Preference == "focal-stats") {
                if (action.Scope == SelectionScope.SelectedPhotos)
                    return paths.Where(IsJpegPath).Where(path => !Directory.Exists(path)).ToArray();
                if (action.Scope == SelectionScope.Folder || action.Scope == SelectionScope.Recursive)
                    return SelectedFolders(paths).Distinct(StringComparer.OrdinalIgnoreCase).ToArray();
            }
            return paths;
        }

        private static IEnumerable<string> SelectedFolders(string[] paths)
        {
            var folders = paths.Where(Directory.Exists).Select(Path.GetFullPath).ToArray();
            if (folders.Length > 0) return folders;
            return paths.Where(IsJpegPath).Where(File.Exists).Select(path => Path.GetDirectoryName(Path.GetFullPath(path)));
        }

        private static string[] ReadSelection(string request)
        {
            Guid id = Guid.ParseExact(request, "B");
            string path = Path.Combine(Path.GetTempPath(), "ClearJPGHDR-" + id.ToString("B") + ".selection");
            using (var file = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.None,
                                             4096, FileOptions.DeleteOnClose))
            using (var reader = new StreamReader(file, Encoding.Unicode))
                return reader.ReadToEnd().Split(new[] { '\0' }, StringSplitOptions.RemoveEmptyEntries);
        }

        private sealed class Report
        {
            public string title { get; set; }
            public string message { get; set; }
            public string[][] failed { get; set; }
            public FocalLength[] focal_lengths { get; set; }
            public string stats_summary { get; set; }
            public string stats_details { get; set; }
            public string prime_estimate { get; set; }
        }

        private sealed class FocalLength
        {
            public double mm { get; set; }
            public int count { get; set; }
            public string sample_path { get; set; }
            public string[] photo_paths { get; set; }
        }

        private static void ShowStatistics(Report report)
        {
            using (var icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath))
            using (var logo = icon.ToBitmap())
            using (var result = new Form { Text = report.title, Font = SystemFonts.MessageBoxFont,
                Icon = icon, AutoScaleMode = AutoScaleMode.Font, FormBorderStyle = FormBorderStyle.Sizable,
                StartPosition = FormStartPosition.Manual, Padding = new Padding(14), SizeGripStyle = SizeGripStyle.Show })
            {
                var layout = new TableLayoutPanel { ColumnCount = 1, RowCount = 5, Dock = DockStyle.Fill };
                layout.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
                layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
                layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
                layout.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
                layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
                layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
                result.Controls.Add(layout);

                var header = new TableLayoutPanel { ColumnCount = 2, RowCount = 1, Dock = DockStyle.Fill, AutoSize = true };
                header.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
                header.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
                header.Controls.Add(new PictureBox { Image = logo, SizeMode = PictureBoxSizeMode.Zoom,
                    Size = new Size(36, 36), Margin = new Padding(0, 0, 10, 5) }, 0, 0);
                header.Controls.Add(new Label { Text = report.stats_summary ?? report.title, AutoSize = true,
                    Anchor = AnchorStyles.Left, UseMnemonic = false }, 1, 0);
                layout.Controls.Add(header, 0, 0);

                var grid = new DataGridView { Dock = DockStyle.Fill, ReadOnly = true, RowHeadersVisible = false,
                    AllowUserToAddRows = false, AllowUserToDeleteRows = false, AllowUserToResizeRows = false,
                    AutoSizeColumnsMode = DataGridViewAutoSizeColumnsMode.Fill, MultiSelect = false,
                    SelectionMode = DataGridViewSelectionMode.FullRowSelect, BackgroundColor = SystemColors.Window,
                    AccessibleName = "焦距统计表" };
                var thumbColumn = new DataGridViewImageColumn { Name = "sample", HeaderText = "照片",
                    ImageLayout = DataGridViewImageCellLayout.Zoom, AutoSizeMode = DataGridViewAutoSizeColumnMode.None,
                    Width = 72, SortMode = DataGridViewColumnSortMode.NotSortable };
                grid.Columns.Add(thumbColumn);
                grid.RowTemplate.Height = 45;
                grid.Columns.Add("mm", "实际焦距");
                grid.Columns.Add("count", "张数");
                grid.Columns.Add("share", "占比");
                grid.Columns["mm"].ValueType = typeof(double);
                grid.Columns["mm"].DefaultCellStyle.Format = "0.############' mm'";
                grid.Columns["count"].ValueType = typeof(int);
                grid.Columns["share"].ValueType = typeof(double);
                grid.Columns["share"].DefaultCellStyle.Format = "P1";
                foreach (var name in new[] { "mm", "count", "share" })
                    grid.Columns[name].SortMode = DataGridViewColumnSortMode.Automatic;
                var lengths = report.focal_lengths ?? new FocalLength[0];
                long total = lengths.Sum(row => (long)row.count);
                foreach (var row in lengths)
                    grid.Rows[grid.Rows.Add(null, row.mm, row.count, total > 0 ? (double)row.count / total : 0)].Tag = row;
                grid.SortCompare += delegate(object sender, DataGridViewSortCompareEventArgs e) {
                    if ((e.Column.Name == "share" || e.Column.Name == "count") && Equals(e.CellValue1, e.CellValue2)) {
                        double first = (double)grid.Rows[e.RowIndex1].Cells["mm"].Value;
                        double second = (double)grid.Rows[e.RowIndex2].Cells["mm"].Value;
                        e.SortResult = grid.SortOrder == SortOrder.Ascending ? first.CompareTo(second) : second.CompareTo(first);
                        e.Handled = true;
                    }
                };
                grid.Sort(grid.Columns["share"], System.ComponentModel.ListSortDirection.Descending);
                layout.Controls.Add(grid, 0, 2);
                grid.Visible = lengths.Length > 0;
                var thumbs = new FocalThumbnails(grid);
                grid.CellMouseClick += delegate(object sender, DataGridViewCellMouseEventArgs e) {
                    if (e.Button != MouseButtons.Left || e.ColumnIndex != 0 || e.RowIndex < 0) return;
                    var photos = new List<KeyValuePair<double, string>>();
                    int start = -1;
                    foreach (DataGridViewRow gridRow in grid.Rows) {
                        var group = (FocalLength)gridRow.Tag;
                        int first = photos.Count;
                        var paths = group.photo_paths;
                        if (paths == null || paths.Length == 0) paths = new[] { group.sample_path };
                        foreach (var path in paths)
                            if (!String.IsNullOrEmpty(path)) photos.Add(new KeyValuePair<double, string>(group.mm, path));
                        if (gridRow.Index == e.RowIndex && photos.Count > first) start = first;
                    }
                    if (start >= 0)
                        using (var preview = new FocalPreview(photos, start, result)) preview.ShowDialog(result);
                };

                string details = report.stats_summary == null ? report.message : report.stats_details;
                TextBox detailBox = null, estimate = null;
                if (!String.IsNullOrEmpty(details))
                {
                    detailBox = StatisticsText(details, "处理详情", 62);
                    layout.Controls.Add(detailBox, 0, 3);
                }
                if (lengths.Length > 0 && !String.IsNullOrEmpty(report.prime_estimate))
                {
                    estimate = StatisticsText("推荐定焦\n" + report.prime_estimate, "推荐定焦", 75);
                    layout.Controls.Add(estimate, 0, 1);
                }
                var buttons = new FlowLayoutPanel { Dock = DockStyle.Fill, AutoSize = true,
                    FlowDirection = FlowDirection.RightToLeft, Padding = new Padding(0, 5, 0, 0) };
                var ok = new Button { Text = "确定", AutoSize = true, DialogResult = DialogResult.OK };
                buttons.Controls.Add(ok);
                layout.Controls.Add(buttons, 0, 4);
                result.AcceptButton = ok;
                result.CancelButton = ok;
                Action fitEstimate = delegate {
                    if (estimate == null) return;
                    int width = Math.Max(32, layout.ClientSize.Width - SystemInformation.VerticalScrollBarWidth - 18);
                    int measured = TextRenderer.MeasureText(estimate.Text, estimate.Font, new Size(width, Int32.MaxValue),
                        TextFormatFlags.WordBreak | TextFormatFlags.NoPrefix | TextFormatFlags.TextBoxControl).Height + 12;
                    estimate.Height = Math.Min(measured, Math.Max(45, result.ClientSize.Height / 3));
                };
                result.Load += delegate {
                    var area = Screen.FromPoint(Cursor.Position).WorkingArea;
                    var usable = new Size(Math.Max(1, area.Width - 16), Math.Max(1, area.Height - 16));
                    result.Width = Math.Min(Math.Max(555, 37 * result.Font.Height), usable.Width);
                    int fixedHeight = result.Height - result.ClientSize.Height + result.Padding.Vertical + header.Height + buttons.Height + 28;
                    int frameHeight = fixedHeight + (estimate == null ? 0 : 8 * result.Font.Height)
                        + (detailBox == null ? 0 : detailBox.Height + 6) + (lengths.Length == 0 ? 0 : grid.ColumnHeadersHeight);
                    result.MinimumSize = new Size(Math.Min(410, usable.Width),
                        Math.Min(usable.Height, frameHeight + Math.Min(1, lengths.Length) * grid.RowTemplate.Height));
                    result.Height = Math.Min(usable.Height, frameHeight + Math.Min(9, lengths.Length) * grid.RowTemplate.Height);
                    result.Location = new Point(area.Left + (area.Width - result.Width) / 2, area.Top + (area.Height - result.Height) / 2);
                    fitEstimate();
                };
                result.ClientSizeChanged += delegate { fitEstimate(); };
                result.Shown += delegate { thumbs.Refresh(); };
                try { result.ShowDialog(); } finally { thumbs.Dispose(); }
            }
        }

        private static TextBox StatisticsText(string text, string label, int height)
        {
            return new TextBox { Text = text.Replace("\r\n", "\n").Replace("\n", Environment.NewLine),
                AccessibleName = label, ReadOnly = true, Multiline = true, ScrollBars = ScrollBars.Vertical,
                Height = height, Anchor = AnchorStyles.Left | AnchorStyles.Right, BackColor = SystemColors.Window };
        }

        private sealed class FocalThumbnails : IDisposable
        {
            [ComImport, Guid("BCC18B79-BA16-442F-80C4-8A59C30C463B"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
            private interface IShellItemImageFactory
            {
                [PreserveSig] int GetImage(Size size, uint flags, out IntPtr bitmap);
            }
            [DllImport("shell32.dll", CharSet = CharSet.Unicode, PreserveSig = true)]
            private static extern int SHCreateItemFromParsingName(string path, IntPtr context, ref Guid iid,
                [MarshalAs(UnmanagedType.Interface)] out IShellItemImageFactory factory);
            [DllImport("gdi32.dll")]
            private static extern bool DeleteObject(IntPtr handle);

            private readonly DataGridView grid;
            private readonly Dictionary<string, Bitmap> cache = new Dictionary<string, Bitmap>(StringComparer.OrdinalIgnoreCase);
            private readonly Bitmap placeholder = new Bitmap(36, 24);
            private bool busy, closed;

            public FocalThumbnails(DataGridView grid)
            {
                this.grid = grid;
                using (var g = Graphics.FromImage(placeholder)) {
                    var pen = SystemPens.GrayText;
                    g.DrawRectangle(pen, 6, 3, 23, 17);
                    g.DrawLines(pen, new[] { new Point(7, 18), new Point(14, 11), new Point(17, 14),
                        new Point(21, 9), new Point(28, 16) });
                }
                grid.Columns[0].DefaultCellStyle.NullValue = placeholder;
                grid.CellFormatting += delegate(object sender, DataGridViewCellFormattingEventArgs e) {
                    if (e.ColumnIndex != 0 || e.RowIndex < 0) return;
                    var path = ((FocalLength)grid.Rows[e.RowIndex].Tag).sample_path;
                    Bitmap image;
                    e.Value = path != null && cache.TryGetValue(path, out image) && image != null ? image : placeholder;
                    e.FormattingApplied = true;
                };
                grid.Scroll += delegate { Refresh(); };
                grid.Sorted += delegate { Refresh(); };
                grid.SizeChanged += delegate { Refresh(); };
            }

            public async void Refresh()
            {
                if (busy || closed || !grid.Visible || !grid.IsHandleCreated) return;
                busy = true;
                try {
                    while (!closed) {
                        int first = grid.FirstDisplayedScrollingRowIndex;
                        if (first < 0) break;
                        var visible = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
                        for (int i = first; i < Math.Min(grid.Rows.Count, first + grid.DisplayedRowCount(true)); i++) {
                            string path = ((FocalLength)grid.Rows[i].Tag).sample_path;
                            if (!String.IsNullOrEmpty(path)) visible.Add(path);
                        }
                        foreach (var stale in cache.Keys.Where(key => !visible.Contains(key)).ToArray()) {
                            if (cache[stale] != null) cache[stale].Dispose();
                            cache.Remove(stale);
                        }
                        string next = visible.FirstOrDefault(path => !cache.ContainsKey(path));
                        if (next == null) break;
                        var image = await Task.Run(() => Read(next));
                        if (closed) { if (image != null) image.Dispose(); break; }
                        cache[next] = image;
                        grid.InvalidateColumn(0);
                    }
                } finally { busy = false; }
            }

            private static Bitmap Read(string path)
            {
                IShellItemImageFactory factory = null;
                IntPtr handle = IntPtr.Zero;
                try {
                    if (!File.Exists(path)) return null;
                    Guid iid = typeof(IShellItemImageFactory).GUID;
                    if (SHCreateItemFromParsingName(path, IntPtr.Zero, ref iid, out factory) < 0) return null;
                    // SIIGBF_THUMBNAILONLY requests Explorer's correctly oriented photo preview.
                    if (factory.GetImage(new Size(104, 78), 8, out handle) < 0 || handle == IntPtr.Zero) return null;
                    return Image.FromHbitmap(handle);
                } catch (ExternalException) { return null; }
                  catch (ArgumentException) { return null; }
                  catch (OutOfMemoryException) { return null; } // GDI+ also uses this for an invalid bitmap.
                finally {
                    if (handle != IntPtr.Zero) DeleteObject(handle);
                    if (factory != null) Marshal.ReleaseComObject(factory);
                }
            }

            public void Dispose()
            {
                closed = true;
                foreach (var bitmap in cache.Values) if (bitmap != null) bitmap.Dispose();
                cache.Clear();
                placeholder.Dispose();
            }
        }

        private sealed class FocalPreview : Form
        {
            private readonly List<KeyValuePair<double, string>> photos;
            private readonly PictureBox picture = new PictureBox { Dock = DockStyle.Fill, SizeMode = PictureBoxSizeMode.Zoom,
                BackColor = SystemColors.ControlDarkDark, Margin = Padding.Empty };
            private readonly Label status = new Label { Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleCenter,
                ForeColor = SystemColors.ControlLightLight };
            private readonly Label caption = new Label { Dock = DockStyle.Fill, AutoEllipsis = true, UseMnemonic = false,
                TextAlign = ContentAlignment.MiddleLeft };
            private readonly Button previous = new Button { Text = "上一张", AutoSize = true };
            private readonly Button next = new Button { Text = "下一张", AutoSize = true };
            private readonly int imageLimit;
            private int index;
            private bool loading;

            internal FocalPreview(List<KeyValuePair<double, string>> photos, int start, Form owner)
            {
                this.photos = photos;
                index = start;
                Text = "照片预览";
                Icon = owner.Icon;
                Font = owner.Font;
                StartPosition = FormStartPosition.CenterParent;
                var area = Screen.FromControl(owner).WorkingArea.Size;
                imageLimit = Math.Max(area.Width, area.Height);
                MinimumSize = new Size(Math.Min(380, area.Width), Math.Min(260, area.Height));
                Size = new Size(Math.Min(1000, area.Width * 9 / 10), Math.Min(760, area.Height * 9 / 10));
                var layout = new TableLayoutPanel { ColumnCount = 1, RowCount = 2, Dock = DockStyle.Fill };
                layout.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
                layout.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
                layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
                Controls.Add(layout);
                layout.Controls.Add(picture, 0, 0);
                picture.Controls.Add(status);
                var bar = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 3, RowCount = 1,
                    AutoSize = true, Padding = new Padding(8, 3, 8, 3) };
                bar.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
                bar.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
                bar.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
                bar.Controls.Add(caption, 0, 0);
                bar.Controls.Add(previous, 1, 0);
                bar.Controls.Add(next, 2, 0);
                layout.Controls.Add(bar, 0, 1);
                previous.Click += delegate { Navigate(index - 1); };
                next.Click += delegate { Navigate(index + 1); };
                Shown += delegate { Navigate(index); };
                FormClosed += delegate { ReplaceImage(null); };
            }

            protected override bool ProcessCmdKey(ref Message message, Keys key)
            {
                if (key == Keys.Escape) { Close(); return true; }
                if (key == Keys.Left) { Navigate(index - 1); return true; }
                if (key == Keys.Right) { Navigate(index + 1); return true; }
                return base.ProcessCmdKey(ref message, key);
            }

            private void ReplaceImage(Bitmap image)
            {
                var old = picture.Image;
                picture.Image = image;
                if (old != null) old.Dispose();
            }

            private async void Navigate(int target)
            {
                if (target < 0 || target >= photos.Count) return;
                index = target;
                var photo = photos[target];
                caption.Text = String.Format("{0} / {1}　{2:0.############} mm　{3}",
                    target + 1, photos.Count, photo.Key, Path.GetFileName(photo.Value));
                previous.Enabled = target > 0;
                next.Enabled = target < photos.Count - 1;
                ReplaceImage(null);
                status.Text = "正在载入照片…";
                status.Visible = true;
                if (loading) return;
                loading = true;
                try {
                    while (!IsDisposed && !Disposing) {
                        int requested = index;
                        var path = photos[requested].Value;
                        var image = await Task.Run(() => ReadPreview(path, imageLimit));
                        if (IsDisposed || Disposing || index != requested) {
                            if (image != null) image.Dispose();
                            continue;
                        }
                        ReplaceImage(image);
                        status.Text = image == null ? "无法读取这张照片" : "";
                        status.Visible = image == null;
                        break;
                    }
                } finally { loading = false; }
            }

            private static Bitmap ReadPreview(string path, int limit)
            {
                try {
                    using (var file = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
                    using (var source = Image.FromStream(file, true, false)) {
                        int orientation = 1;
                        if (Array.IndexOf(source.PropertyIdList, 0x112) >= 0) {
                            var bytes = source.GetPropertyItem(0x112).Value;
                            if (bytes != null && bytes.Length >= 2) orientation = BitConverter.ToUInt16(bytes, 0);
                        }
                        double scale = Math.Min(1.0, (double)limit / Math.Max(source.Width, source.Height));
                        var bitmap = new Bitmap(Math.Max(1, (int)Math.Round(source.Width * scale)),
                                                Math.Max(1, (int)Math.Round(source.Height * scale)));
                        try {
                            using (var g = Graphics.FromImage(bitmap)) {
                                g.InterpolationMode = System.Drawing.Drawing2D.InterpolationMode.HighQualityBicubic;
                                g.DrawImage(source, new Rectangle(Point.Empty, bitmap.Size), 0, 0,
                                    source.Width, source.Height, GraphicsUnit.Pixel);
                            }
                            var transforms = new[] { RotateFlipType.RotateNoneFlipNone, RotateFlipType.RotateNoneFlipX,
                                RotateFlipType.Rotate180FlipNone, RotateFlipType.Rotate180FlipX, RotateFlipType.Rotate90FlipX,
                                RotateFlipType.Rotate90FlipNone, RotateFlipType.Rotate270FlipX, RotateFlipType.Rotate270FlipNone };
                            if (orientation >= 2 && orientation <= 8) bitmap.RotateFlip(transforms[orientation - 1]);
                            return bitmap;
                        } catch { bitmap.Dispose(); throw; }
                    }
                } catch (IOException) { return null; }
                  catch (UnauthorizedAccessException) { return null; }
                  catch (ArgumentException) { return null; }
                  catch (ExternalException) { return null; }
                  catch (OutOfMemoryException) { return null; } // GDI+ also reports invalid image data this way.
            }
        }

        private sealed class ProgressWindow : Form
        {
            private readonly Label status = new Label { Text = "正在准备处理…", AutoSize = true };
            private readonly ProgressBar bar = new ProgressBar {
                Width = 320, Height = 18, Style = ProgressBarStyle.Marquee, AccessibleName = "处理进度"
            };
            private volatile int handled;
            private volatile int total = -1;
            private volatile bool queued;
            private bool finished;

            private readonly MenuAction action;

            internal ProgressWindow(MenuAction action)
            {
                this.action = action;
                Text = "正在" + action.Title;
                Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
                Font = SystemFonts.MessageBoxFont;
                AutoScaleMode = AutoScaleMode.Font;
                AutoSize = true;
                AutoSizeMode = AutoSizeMode.GrowAndShrink;
                ControlBox = false;
                FormBorderStyle = FormBorderStyle.FixedDialog;
                StartPosition = FormStartPosition.CenterScreen;
                var layout = new TableLayoutPanel { ColumnCount = 1, AutoSize = true,
                    Dock = DockStyle.Fill, Padding = new Padding(16) };
                layout.Controls.Add(status);
                layout.Controls.Add(bar);
                Controls.Add(layout);
                FormClosing += delegate(object sender, FormClosingEventArgs e) {
                    if (!finished && e.CloseReason == CloseReason.UserClosing) e.Cancel = true;
                };
            }

            internal Report ProcessSelection(string[] paths)
            {
                Task<Report> work = null;
                using (var timer = new System.Windows.Forms.Timer { Interval = 100 })
                {
                    timer.Tick += delegate {
                        int count = total, done = handled;
                        if (count < 0) {
                            status.Text = queued ? "正在等待前一批照片处理完成…" : "正在准备处理…";
                            return;
                        }
                        status.Text = String.Format("已处理 {0} / {1}", done, count);
                        bar.Style = count == 1 && done == 0 ? ProgressBarStyle.Marquee : ProgressBarStyle.Continuous;
                        bar.Maximum = Math.Max(1, count);
                        bar.Value = done;
                    };
                    Shown += delegate {
                        timer.Start();
                        work = Task.Run(() => {
                            using (var mutex = new Mutex(false, @"Local\ClearJPGHDR.PhotoWorker"))
                            {
                                try {
                                    if (!mutex.WaitOne(0)) { queued = true; mutex.WaitOne(); }
                                } catch (AbandonedMutexException) { }
                                queued = false;
                                try { return ProcessPhotos(action, paths, (done, count) => { total = count; handled = done; }); }
                                finally { mutex.ReleaseMutex(); }
                            }
                        });
                        work.ContinueWith(completed => { finished = true; Close(); },
                                          TaskScheduler.FromCurrentSynchronizationContext());
                    };
                    ShowDialog();
                }
                return work.GetAwaiter().GetResult();
            }
        }

        private static Report ProcessPhotos(MenuAction action, string[] paths, Action<int, int> progress)
        {
            string root = AppDomain.CurrentDomain.BaseDirectory;
            var start = new ProcessStartInfo(Path.Combine(root, @"runtime\python.exe"));
            start.Arguments = "-I -B -X utf8 \"" + Path.Combine(root, "clear_hdr.py") + "\" --stdin-paths --progress"
                + " --action " + action.Preference
                + (action.Scope == SelectionScope.Legacy ? "" : action.Scope == SelectionScope.SelectedPhotos
                    ? " --input-kind files" : " --input-kind folders")
                + (action.Scope == SelectionScope.Recursive ? " --recursive" : "")
                + (action.Preference != "focal-stats" && ReadOption("BackupEnabled", false) ? " --backup" : "");
            start.WorkingDirectory = root;
            start.UseShellExecute = false;
            start.CreateNoWindow = true;
            start.RedirectStandardInput = true;
            start.RedirectStandardOutput = start.RedirectStandardError = true;
            start.StandardOutputEncoding = start.StandardErrorEncoding = Encoding.UTF8;
            using (var process = Process.Start(start))
            {
                Task<string> output = process.StandardOutput.ReadToEndAsync();
                var errors = new StringBuilder();
                process.ErrorDataReceived += delegate(object sender, DataReceivedEventArgs e) {
                    if (e.Data == null) return;
                    string[] parts = e.Data.Split(' ');
                    int done, count;
                    if (parts.Length == 3 && parts[0] == "PROGRESS" && Int32.TryParse(parts[1], out done)
                        && Int32.TryParse(parts[2], out count) && done >= 0 && done <= count)
                        progress(done, count);
                    else errors.AppendLine(e.Data);
                };
                process.BeginErrorReadLine();
                var json = new JavaScriptSerializer { MaxJsonLength = Int32.MaxValue };
                byte[] selection = Encoding.UTF8.GetBytes(json.Serialize(paths));
                using (Stream input = process.StandardInput.BaseStream)
                    input.Write(selection, 0, selection.Length);
                process.WaitForExit();
                string error = errors.ToString().Trim();
                if (String.IsNullOrWhiteSpace(output.Result))
                    throw new IOException(error.Length == 0 ? "照片处理程序未返回结果。" : error);
                var report = json.Deserialize<Report>(output.Result);
                if (report == null || report.failed == null || String.IsNullOrEmpty(report.title)
                    || String.IsNullOrEmpty(report.message))
                    throw new IOException("无法读取照片处理结果。");
                if (process.ExitCode != (report.failed.Length == 0 ? 0 : 1))
                    throw new IOException("照片处理程序异常退出。\n" + error);
                return report;
            }
        }
    }

    internal sealed class SettingsWindow : Form
    {
        private readonly CheckBox[] menus = ExplorerMenu.Actions.Select(a => new CheckBox {
            Text = a.Title, Checked = a.Enabled, AutoSize = true, Tag = a
        }).ToArray();
        private readonly CheckBox backup = new CheckBox { Text = "保留原图备份", AutoSize = true };
        private readonly Label menuLocation = new Label { AutoSize = true, ForeColor = SystemColors.GrayText };
        private readonly Label backupHint = new Label {
            AutoSize = true, ForeColor = SystemColors.GrayText,
            Text = "例如：照片.jpg_original。同名备份已存在时保留原图并提示失败。"
        };

        internal SettingsWindow()
        {
            Text = App.Title;
            Font = SystemFonts.MessageBoxFont;
            Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            AutoScaleMode = AutoScaleMode.Font;
            AutoSize = true;
            AutoSizeMode = AutoSizeMode.GrowAndShrink;
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            var layout = new TableLayoutPanel { AutoSize = true, ColumnCount = 1,
                Dock = DockStyle.Fill, Padding = new Padding(20, 14, 20, 18) };
            Controls.Add(layout);
            AddSection(layout, "右键菜单管理", menus.Cast<Control>().Concat(new[] { menuLocation }).ToArray());
            var placement = new FlowLayoutPanel { AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, WrapContents = false };
            foreach (var scope in new[] { SelectionScope.SelectedPhotos, SelectionScope.Folder, SelectionScope.Recursive }) {
                string title = scope == SelectionScope.SelectedPhotos ? "所选照片" :
                    scope == SelectionScope.Folder ? "仅当前文件夹" : "当前文件夹及子文件夹";
                var option = new CheckBox { AutoSize = true, Text = title, Checked = ExplorerMenu.IsDirect(scope), Tag = scope };
                option.Click += delegate { Save(option, ExplorerMenu.PlacementKey(scope)); };
                placement.Controls.Add(option);
            }
            AddSection(layout, "一级菜单显示的范围", placement, new Label { AutoSize = true, ForeColor = SystemColors.GrayText,
                Text = "未勾选的范围收在「更多操作」中。" });
            AddSection(layout, "照片处理", backup, backupHint);
            AddSection(layout, "画质说明", new Label { AutoSize = true,
                Text = "清除增益图不会降低 JPG 主图的清晰度或分辨率，但会移除原来的 HDR 高光效果。工具不会重新压缩主图。\n\n"
                    + "实测三份样本，处理前后的主图压缩数据和解码后的每个像素都相同，EXIF 和已有的 ICC 色彩配置也保持一致。\n\n"
                    + "去除机身序列号不会重新压缩 JPG 主图。照片的分辨率、清晰度和色彩保持不变，原有的 HDR 增益图和高光效果也会保留。"
                    + "实测主图压缩数据和 HDR 增益图在处理前后逐字节一致。无法单独清除机身序列号时，工具会跳过该照片并保留原图。" });
            backup.Checked = App.ReadOption("BackupEnabled", false);
            UpdateHints();
            foreach (var menu in menus)
                menu.Click += delegate(object sender, EventArgs e) {
                    var option = (CheckBox)sender;
                    Save(option, ((MenuAction)option.Tag).Id);
                };
            backup.Click += delegate { Save(backup, "BackupEnabled"); };
        }

        private static void AddSection(TableLayoutPanel layout, string title, params Control[] controls)
        {
            var group = new GroupBox { Text = title, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink,
                Dock = DockStyle.Fill, MinimumSize = new Size(420, 0), Padding = new Padding(14, 6, 14, 12),
                Margin = new Padding(0, 4, 0, 8) };
            var contents = new FlowLayoutPanel { FlowDirection = FlowDirection.TopDown, WrapContents = false,
                Dock = DockStyle.Fill, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink };
            foreach (var control in controls) {
                if (control is Label) {
                    control.MaximumSize = new Size(400, 0);
                    control.Margin = new Padding(3, 6, 3, 3);
                }
                contents.Controls.Add(control);
            }
            group.Controls.Add(contents);
            layout.Controls.Add(group);
        }

        private void UpdateHints()
        {
            backupHint.Visible = backup.Checked;
            menuLocation.Visible = menus.Any(m => m.Checked);
            menuLocation.Text = Environment.OSVersion.Version.Build >= 22000 && !ExplorerMenu.IsModernEnabled()
                ? "菜单位置：右键 → 显示更多选项" : "菜单位置：右键菜单";
        }

        private void Save(CheckBox option, string name)
        {
            var action = option.Tag as MenuAction;
            bool menuChanged = action != null || option.Tag is SelectionScope;
            bool previous = action != null ? action.Enabled : option.Tag is SelectionScope
                ? ExplorerMenu.IsDirect((SelectionScope)option.Tag) : App.ReadOption(name, false);
            try
            {
                App.WriteOption(name, option.Checked);
                if (menuChanged) ExplorerMenu.ApplyRegistration();
            }
            catch (Exception e)
            {
                try {
                    App.WriteOption(name, previous);
                    if (menuChanged) ExplorerMenu.ApplyRegistration();
                } catch (Exception restore) {
                    MessageBox.Show(this, restore.Message, "无法恢复原设置", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                }
                option.Checked = App.ReadOption(name, previous);
                MessageBox.Show(this, e.Message, "无法保存设置", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            }
            UpdateHints();
        }
    }
}
