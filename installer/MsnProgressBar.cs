using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Windows.Forms;

namespace ToriiMessengerSetup
{
    /// <summary>
    /// The progress bar of 2005's Messenger: a pale blue frame with glossy blue blocks, drawn ourselves (Windows 10's own
    /// bar is a flat green strip).
    /// </summary>
    internal sealed class MsnProgressBar : Control
    {
        private int _value;

        public MsnProgressBar()
        {
            SetStyle(ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.UserPaint | ControlStyles.ResizeRedraw, true);
        }

        /// <summary>0 to 100.</summary>
        public int Value
        {
            get => _value;
            set
            {
                value = Math.Max(0, Math.Min(100, value));
                if (value == _value)
                    return;
                _value = value;
                Invalidate();
            }
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            var g = e.Graphics;
            var r = new Rectangle(0, 0, Width - 1, Height - 1);
            using (var back = new LinearGradientBrush(r, Color.FromArgb(0xF4, 0xF8, 0xFE), Color.White, 90f))
                g.FillRectangle(back, r);
            using (var frame = new Pen(Color.FromArgb(0x7F, 0x9D, 0xB9)))
                g.DrawRectangle(frame, r);

            var inner = new Rectangle(2, 2, Width - 4, Height - 4);
            var filled = inner.Width * _value / 100;
            if (filled <= 0)
                return;
            const int block = 8, gap = 2;
            using (var blue = new LinearGradientBrush(inner, Color.FromArgb(0x9C, 0xC9, 0xFF), Color.FromArgb(0x1F, 0x5C, 0xB5), 90f))
            using (var shine = new SolidBrush(Color.FromArgb(110, 255, 255, 255)))
            {
                blue.InterpolationColors = new ColorBlend
                {
                    Colors = new[] { Color.FromArgb(0xC4, 0xE0, 0xFF), Color.FromArgb(0x5A, 0x9B, 0xE8), Color.FromArgb(0x1F, 0x5C, 0xB5), Color.FromArgb(0x3D, 0x7F, 0xD8) },
                    Positions = new[] { 0f, 0.45f, 0.8f, 1f },
                };
                for (var x = inner.Left; x < inner.Left + filled; x += block + gap)
                {
                    var w = Math.Min(block, inner.Left + filled - x);
                    g.FillRectangle(blue, x, inner.Top, w, inner.Height);
                    g.FillRectangle(shine, x, inner.Top, w, Math.Max(1, inner.Height / 3));
                }
            }
        }
    }
}
