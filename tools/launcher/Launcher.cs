// Baixai.exe: abre o Baixaí usando o Python que vem dentro do pacote.
// Layout esperado ao lado do .exe:  python\pythonw.exe  e  app\app.py
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("Baixaí")]
[assembly: AssemblyProduct("Baixaí")]
[assembly: AssemblyDescription("Baixador de vídeos, áudios e imagens")]
[assembly: AssemblyVersion("1.0.0.0")]

static class Launcher
{
    [STAThread]
    static int Main(string[] args)
    {
        string dir = AppDomain.CurrentDomain.BaseDirectory;
        string py = Path.Combine(dir, "python", "pythonw.exe");
        string app = Path.Combine(dir, "app", "app.py");
        if (!File.Exists(py) || !File.Exists(app))
        {
            MessageBox.Show("Não encontrei os arquivos do Baixaí ao lado deste programa.\n\nReinstale o Baixaí.",
                            "Baixaí", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
        string extra = "";
        foreach (string a in args) extra += " \"" + a.Replace("\"", "") + "\"";
        var psi = new ProcessStartInfo(py, "\"" + app + "\"" + extra)
        {
            WorkingDirectory = Path.Combine(dir, "app"),
            UseShellExecute = false,
        };
        try
        {
            Process.Start(psi);
        }
        catch (Exception e)
        {
            MessageBox.Show("Não consegui abrir o Baixaí:\n" + e.Message, "Baixaí",
                            MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
        return 0;
    }
}
