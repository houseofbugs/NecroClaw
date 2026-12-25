namespace NecroClawDesktop;

internal static class Program
{
    [STAThread]
    private static void Main(string[] args)
    {
        int port = 8088;
        string? customUrl = null;
        bool startFullscreen = false;

        for (int i = 0; i < args.Length; i++)
        {
            string arg = args[i];
            if ((arg.Equals("--port", StringComparison.OrdinalIgnoreCase) || arg.Equals("-p", StringComparison.OrdinalIgnoreCase))
                && i + 1 < args.Length
                && int.TryParse(args[i + 1], out int parsedPort)
                && parsedPort > 0 && parsedPort <= 65535)
            {
                port = parsedPort;
                i++;
            }
            else if (arg.Equals("--url", StringComparison.OrdinalIgnoreCase) && i + 1 < args.Length)
            {
                customUrl = args[i + 1];
                i++;
            }
            else if (arg.Equals("--fullscreen", StringComparison.OrdinalIgnoreCase))
            {
                startFullscreen = true;
            }
        }

        ApplicationConfiguration.Initialize();
        Application.Run(new MainForm(port, customUrl, startFullscreen));
    }
}
