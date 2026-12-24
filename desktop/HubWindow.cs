using System;
using System.Drawing;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Diagnostics;
using System.Windows.Forms;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Collections.Generic;

[assembly: System.Reflection.AssemblyTitle("AI Sync Hub Core")]
[assembly: System.Reflection.AssemblyVersion("0.4.0.0")]
[assembly: System.Reflection.AssemblyFileVersion("0.4.0.0")]
[assembly: System.Reflection.AssemblyInformationalVersion("0.4.0-dev")]
[assembly: ComVisible(false)]

[ComVisible(true), ClassInterface(ClassInterfaceType.None)]
public sealed class HubWindow : Form, EnvironmentReady, ControllerReady, NavigationStarting, ResourceHandler {
    [DllImport("WebView2Loader.dll", CharSet=CharSet.Unicode, ExactSpelling=true)]
    private static extern int CreateCoreWebView2EnvironmentWithOptions(
        string folder, string data, IntPtr options, EnvironmentReady handler);
    [DllImport("user32.dll")] static extern bool DestroyIcon(IntPtr icon);
    private readonly string root, profile;
    private readonly bool smoke;
    private string url;
    private Size normalSize;
    private long navToken,resourceToken;
    private string launchKey;
    private BrowserController controller;
    private BrowserView view;
    private Process child;
    private bool closing;
    private readonly Timer deadline = new Timer();
    private readonly Label status = new Label();
    private int result = 1;

    static string Hash(string path) {
        using (var f=File.OpenRead(path))
        using (var h=SHA256.Create())
            return BitConverter.ToString(h.ComputeHash(f)).Replace("-","").ToLowerInvariant();
    }

    public HubWindow(string session, bool runTest) {
        smoke=runTest;
        root=Directory.GetParent(AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\')).FullName;
        profile=session==null ? root : Path.Combine(root,"tests","session-"+session);
        Text="AI Sync Hub Core" + (session==null ? "" : "  ·  Synthetic");
        StartPosition=FormStartPosition.CenterScreen;
        AutoScaleMode=AutoScaleMode.Dpi;
        MinimumSize=new Size(670,510);
        ClientSize=new Size(1160,740);
        BackColor=Color.White;
        status.Text="AI Sync Hub Core   ·   Запуск…";
        status.Dock=DockStyle.Fill;
        status.TextAlign=ContentAlignment.MiddleCenter;
        status.Font=new Font("Segoe UI",12);
        Controls.Add(status);
        deadline.Interval=smoke?45000:30000;
        deadline.Tick+=delegate{Fail("timeout");};
        Shown+=delegate{
            try {
                using(var bmp=new Bitmap(Path.Combine(root,"core","app-icon.png"))) {
                    var icon=bmp.GetHicon();
                    Icon=(Icon)Icon.FromHandle(icon).Clone();
                    DestroyIcon(icon);
                }
                deadline.Start();
                StartHost(session);
            } catch(Exception e){Fail("launch-"+e.GetType().Name);}
        };
    }

    private void StartHost(string session) {
        string bin=Path.Combine(root,"bin");
#if HUB_PUBLIC_RUNTIME
        string inventory=Path.Combine(root,"desktop","runtime-public.lock.json");
        if(Hash(inventory)!="1a8f5e3df7828230c88f583558be67fecfde14a6764636c1ed039134659407f6")
            throw new InvalidDataException();
#else
        string inventory=Path.Combine(root,"desktop","runtime.lock.json");
        if(Hash(inventory)!="7b4af71a312445cc968f924b71153e96f689fddd2ae98f433cc6373c5d8e9a58")
            throw new InvalidDataException();
#endif
        foreach(string line in File.ReadLines(inventory)) {
            var fields=line.Split('"');
            if(fields.Length==5 && Hash(Path.Combine(bin,fields[1]))!=fields[3])
                throw new InvalidDataException();
        }
        // These settings apply only to this window and its own WebView2 subprocesses.
        foreach (string key in Environment.GetEnvironmentVariables().Keys)
            if(key.StartsWith("WEBVIEW2_",StringComparison.OrdinalIgnoreCase))
                Environment.SetEnvironmentVariable(key,null);
        Environment.SetEnvironmentVariable("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS",
            "--disable-background-networking --disable-component-update --disable-sync --no-first-run "+
            "--disable-default-apps --disable-extensions --disable-breakpad --disable-domain-reliability "+
            "--proxy-server=127.0.0.1:9 --proxy-bypass-list=127.0.0.1 "+
            "--host-resolver-rules=\"MAP * ~NOTFOUND, EXCLUDE 127.0.0.1\" "+
            "--disable-features=OptimizationHints,MediaRouter,Translate,msEdgeShopping,msEdgeCollections");
        var info=new ProcessStartInfo(Path.Combine(bin,"python.exe"),
            "-I -S -B pilot.py --desktop-stdin"+(session==null?"":" --test "+session)+(smoke?" --ui-smoke":""));
        info.WorkingDirectory=root;
        info.UseShellExecute=false;
        info.CreateNoWindow=true;
        info.RedirectStandardOutput=true;
        info.RedirectStandardInput=true;
        info.RedirectStandardError=true;
        child=new Process();
        child.StartInfo=info;
        child.EnableRaisingEvents=true;
        child.OutputDataReceived+=delegate(object sender,DataReceivedEventArgs args){
            if(args.Data!=null)Dispatch(delegate{Receive(args.Data);});
        };
        child.ErrorDataReceived+=delegate(object sender,DataReceivedEventArgs args){
            if(smoke && args.Data!=null)Console.Error.WriteLine(args.Data);
        };
        child.Exited+=delegate{Dispatch(delegate{Fail("host-exit");});};
        var bytes=new byte[32];
        using(var random=RandomNumberGenerator.Create())random.GetBytes(bytes);
        launchKey=BitConverter.ToString(bytes).Replace("-","");
        child.Start();
        child.StandardInput.WriteLine(launchKey);
        child.StandardInput.Flush();
        child.BeginOutputReadLine();
        child.BeginErrorReadLine();
    }
    private void Dispatch(Action a) {
        try {if(!closing && IsHandleCreated) BeginInvoke(new Action(delegate{if(!closing)a();}));}
        catch(InvalidOperationException){}
    }
    private void Receive(string data) {
        if(smoke)Console.WriteLine(data);
        if(url==null && Regex.IsMatch(data,@"^http://127\.0\.0\.1:[0-9]{1,5}/$")) {
            url=data;
            try {
                string folder=Path.Combine(profile,"runtime","WebView2");
                Marshal.ThrowExceptionForHR(CreateCoreWebView2EnvironmentWithOptions(null,folder,IntPtr.Zero,this));
            } catch(Exception e){Fail("webview-"+e.HResult.ToString("X"));}
        } else if(data=="READY") {
            if(!smoke)deadline.Stop();
            result=smoke?1:0;
        } else if(smoke && data=="SMOKE COMPACT") {
            normalSize=Size;
            Width=MinimumSize.Width;
        } else if(smoke && data=="SMOKE RESTORE") {
            Size=normalSize;
        } else if(smoke && data=="SMOKE PASS") {
            if(!Visible || controller==null || view==null){Fail("window");return;}
            result=0;
            Close();
        } else if(smoke && data.StartsWith("SMOKE FAIL")) Fail(data);
    }

    public int Invoke(int hr,BrowserEnvironment env) {
        if(closing)return 0;
        try {
            Marshal.ThrowExceptionForHR(hr);
            env.CreateCoreWebView2Controller(Handle,this);
        }catch(Exception e){Fail("environment-"+e.HResult.ToString("X"));}
        return 0;
    }
    public int Invoke(int hr,BrowserController ctrl) {
        if(closing)return 0;
        try {
            Marshal.ThrowExceptionForHR(hr);
            controller=ctrl;
            ctrl.GetCoreWebView2(out view);
            BrowserSettings settings;
            view.GetSettings(out settings);
            settings.SetMessaging(0);
            settings.SetDialogs(0);
            settings.SetStatus(0);
            settings.SetDevTools(0);
            settings.SetMenus(0);
            settings.SetHostObjects(0);
            settings.SetErrorPage(0);
            view.AddNavigationStarting(this,out navToken);
            view.AddWebResourceRequestedFilter(url+"*",0);
            view.AddWebResourceRequested(this,out resourceToken);
            Fit();
            ctrl.SetVisible(1);
            status.Hide();
            view.Navigate(url);
            ctrl.MoveFocus(0);
        }catch(Exception e){Fail("controller-"+e.HResult.ToString("X"));}
        return 0;
    }
    public int Invoke(BrowserView sender,NavigationArgs args) {
        try {
            string target;
            args.GetUri(out target);
            if(target!=url && !target.StartsWith(url+"#",StringComparison.Ordinal))
                args.SetCancel(1);
        }catch(Exception){Fail("navigation");return -1;}
        return 0;
    }
    public int Invoke(BrowserView sender, ResourceArgs args) {
        try {
            ResourceRequest request;
            RequestHeaders headers;
            string uri;
            args.Request(out request);
            request.Uri(out uri);
            if(!closing && uri.StartsWith(url,StringComparison.Ordinal)) {
                request.Headers(out headers);
                headers.SetHeader("X-Hub-Launch",launchKey);
            }
        }catch(Exception){Fail("private-channel");return -1;}
        return 0;
    }
    private void Fit() {
        if(controller!=null && !closing && WindowState!=FormWindowState.Minimized)
            controller.SetBounds(new Rect{right=ClientSize.Width,bottom=ClientSize.Height});
    }
    protected override void OnResize(EventArgs args) {base.OnResize(args);Fit();}
    protected override void OnMove(EventArgs args) {
        base.OnMove(args);
        if(controller!=null && !closing)controller.NotifyParentWindowPositionChanged();
    }
    private void Fail(string code) {
        if(closing)return;
        deadline.Stop();
        result=2;
        if(smoke)Console.Error.WriteLine("FAIL "+code);
        else MessageBox.Show(this,"Не вдалося запустити Hub Core. Перевірте WebView2, файли runtime і чи не відкрито інше вікно.\n"+code,Text);
        Dispatch(Close);
    }
    protected override void OnFormClosing(FormClosingEventArgs args) {
        closing=true;
        deadline.Stop();
        try {
            if(view!=null){view.RemoveWebResourceRequested(resourceToken);view.RemoveNavigationStarting(navToken);}
            if(controller!=null)controller.Close();
        }catch(COMException){}
        if(child!=null) {
            try {
                if(!child.HasExited) {
                    child.StandardInput.Close();
                    if(!child.WaitForExit(6000)){child.Kill();child.WaitForExit();result=3;}
                }
                if(smoke) {
                    Console.WriteLine("Host exit "+child.ExitCode);
                    if(url!=null) {
                        var listeners=System.Net.NetworkInformation.IPGlobalProperties.GetIPGlobalProperties().GetActiveTcpListeners();
                        int port=new Uri(url).Port;
                        foreach(var endpoint in listeners)
                            if(endpoint.Port==port && endpoint.Address.Equals(System.Net.IPAddress.Loopback))result=4;
                        if(result==0)Console.WriteLine("Listener closed");
                    }
                }
                if(child.ExitCode!=0)result=3;
            }catch(InvalidOperationException){}
            child.Dispose();
        }
        base.OnFormClosing(args);
    }
    [STAThread]
    public static int Main(string[] args) {
        bool smoke=args.Length==2 && args[0]=="--smoke";
        if(args.Length!=0 && (!smoke && (args.Length!=2 || args[0]!="--test") ||
            !Regex.IsMatch(args[1],"^[a-z0-9_-]{1,40}$")))return 64;
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        using(var form=new HubWindow(args.Length==0?null:args[1],smoke)) {
            Application.Run(form);
            return form.result;
        }
    }
}

