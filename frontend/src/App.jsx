import { useEffect, useState } from "react";
import Sidebar from "./components/Sidebar";
import Header from "./components/Header";
import HomePage from "./pages/HomePage";
import ChatPage from "./pages/ChatPage";
import DocumentsPage from "./pages/DocumentsPage";
import WorkspacesPage from "./pages/WorkspacesPage";
import TranslatePage from "./pages/TranslatePage";
import ReportsPage from "./pages/ReportsPage";
import SettingsPage from "./pages/SettingsPage";
import useTheme from "./hooks/useTheme";
import useHashRoute from "./hooks/useHashRoute";
import useNewReports from "./hooks/useNewReports";
import { AppProvider, useApp } from "./context/AppContext";
import LoginPage from "./pages/LoginPage";
import { getKey } from "./lib/api";
import { langOf } from "./lib/i18n";
import AdminPage from "./pages/AdminPage";
import ImagesPage from "./pages/ImagesPage";

// page title + subtitle in each language
const TITLES = {
  en: {
    home: ["Dashboard", "Overview of your documents and activity"],
    translate: ["Translate", "English · नेपाली · हिन्दी"],
    documents: ["Documents", "Upload and manage your files"],
    upload: ["Documents", "Upload and manage your files"],
    reports: ["Reports", "Reports generated from your documents"],
    workspaces: ["Workspaces", "Keep projects separate"],
    settings: ["Settings", "Preferences and account"],
    chat: ["Chat", ""],
    admin: ["Admin", "Departments, users & access"],
    images: ["Images", "Create images from a description"],
  },
  ne: {
    home: ["ड्यासबोर्ड", "तपाईंका कागजात र गतिविधिको सारांश"],
    translate: ["अनुवाद", "English · नेपाली · हिन्दी"],
    documents: ["कागजातहरू", "आफ्ना फाइलहरू अपलोड र व्यवस्थापन गर्नुहोस्"],
    upload: ["कागजातहरू", "आफ्ना फाइलहरू अपलोड र व्यवस्थापन गर्नुहोस्"],
    reports: ["रिपोर्टहरू", "तपाईंका कागजातबाट बनाइएका रिपोर्टहरू"],
    workspaces: ["कार्यक्षेत्रहरू", "परियोजनाहरू छुट्टाछुट्टै राख्नुहोस्"],
    settings: ["सेटिङ", "प्राथमिकता र खाता"],
    chat: ["च्याट", ""],
    admin: ["प्रशासक", "विभाग, प्रयोगकर्ता र पहुँच"],
    images: ["तस्बिरहरू", "विवरणबाट तस्बिर बनाउनुहोस्"],
  },
  hi: {
    home: ["डैशबोर्ड", "आपके दस्तावेज़ों और गतिविधि का अवलोकन"],
    translate: ["अनुवाद", "English · नेपाली · हिन्दी"],
    documents: ["दस्तावेज़", "अपनी फ़ाइलें अपलोड और प्रबंधित करें"],
    upload: ["दस्तावेज़", "अपनी फ़ाइलें अपलोड और प्रबंधित करें"],
    reports: ["रिपोर्ट", "आपके दस्तावेज़ों से बनी रिपोर्ट"],
    workspaces: ["वर्कस्पेस", "प्रोजेक्ट अलग-अलग रखें"],
    settings: ["सेटिंग्स", "प्राथमिकताएँ और खाता"],
    chat: ["चैट", ""],
    admin: ["एडमिन", "विभाग, उपयोगकर्ता और पहुँच"],
    images: ["चित्र", "विवरण से चित्र बनाएँ"],
  },
};

function Shell() {
  const { theme, toggle, setTheme } = useTheme();
  const [route, navigate] = useHashRoute();
  const newReports = useNewReports(route.name);
  const { user, updateUser, conversations, workspaceConversations, newConversation, sendMessage, activeWorkspaceId } = useApp();
  const [collapsed, setCollapsed] = useState(() => {
    try { return localStorage.getItem("patra-collapsed") === "1"; } catch { return false; }
  });
  const [mobileOpen, setMobileOpen] = useState(false);
  const toggleCollapsed = () =>
    setCollapsed((c) => {
      try { localStorage.setItem("patra-collapsed", c ? "0" : "1"); } catch {}
      return !c;
    });

  // ---- language: one setting (user.language) shared by the menu, every page, the bot and the server ----
  const lang = langOf(user.language); // "en" | "ne" | "hi"
  const changeLang = (l) => updateUser({ language: langOf(l) });

  // one-time: the menu used to keep its choice under "patra-lang"; move it into the user settings
  useEffect(() => {
    try {
      const old = localStorage.getItem("patra-lang");
      if (old) {
        if (langOf(old) !== langOf(user.language)) updateUser({ language: langOf(old) });
        localStorage.removeItem("patra-lang");
      }
    } catch {}
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const go = (id) => {
    if (id === "chat") navigate(`chat/${newConversation()}`); // "New Chat" button
    else navigate(id);
  };

  const startChat = (text, files = [], libDocs = []) => {
    const id = newConversation();
    sendMessage(id, text, files, activeWorkspaceId, libDocs);
    navigate(`chat/${id}`);
  };
  // each workspace only shows its own chats
  const wsConversations = workspaceConversations;

  // switching workspace while a chat or report from the old one is open -> leave it
  useEffect(() => {
    if (route.name === "chat") {
      const c = conversations.find((x) => x.id === route.param);
      if (c && (c.workspaceId || "default") !== activeWorkspaceId) navigate("home");
    } else if (route.name === "reports" && route.param) {
      navigate("reports");
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeWorkspaceId]);

  const titles = TITLES[lang] ?? TITLES.en;
  const chatTitle = route.name === "chat" ? conversations.find((c) => c.id === route.param)?.title : null;
  const [baseTitle, subtitle] = titles[route.name] ?? titles.home;
  const title = chatTitle || baseTitle;

  let page;
  switch (route.name) {
    case "chat": page = <ChatPage chatId={route.param} navigate={navigate} />; break;
    case "upload": // old links still work
    case "documents": page = <DocumentsPage navigate={navigate} />; break;
    case "reports": page = <ReportsPage reportId={route.param} navigate={navigate} />; break;
    case "workspaces": page = <WorkspacesPage navigate={navigate} />; break;
    case "translate": page = <TranslatePage />; break;
    case "images": page = <ImagesPage onSend={startChat} navigate={navigate} />; break;
    case "settings": page = <SettingsPage theme={theme} setTheme={setTheme} lang={lang} onLang={changeLang} navigate={navigate} />; break;
    case "admin": page = user.role === "admin" ? <AdminPage /> : <HomePage userName={user.name.split(" ")[0]} onSend={startChat} onNavigate={navigate} />; break;
    default: page = <HomePage userName={user.name.split(" ")[0]} onSend={startChat} onNavigate={navigate} />;
  }

  return (
    <div className="flex h-full overflow-hidden">
      <Sidebar
        active={route.name === "chat" ? `chat/${route.param}` : route.name}
        onNavigate={go}
        collapsed={collapsed}
        onToggle={toggleCollapsed}
        mobileOpen={mobileOpen}
        onCloseMobile={() => setMobileOpen(false)}
        theme={theme}
        onToggleTheme={toggle}
        lang={lang}
        onLang={changeLang}
        user={user}
        recents={wsConversations}
        badges={{ reports: newReports }}
      />
      <main className="flex min-h-0 min-w-0 flex-1 flex-col bg-bg">
        <Header title={title} subtitle={subtitle} onMenu={() => setMobileOpen(true)} theme={theme} onToggleTheme={toggle} onManageWorkspaces={() => navigate("workspaces")} />
        {page}
      </main>
    </div>
  );
}

export default function App() {
  const [authed, setAuthed] = useState(() => !!getKey());

  useEffect(() => {
    const out = () => setAuthed(false);
    window.addEventListener("patra-unauthorized", out);
    return () => window.removeEventListener("patra-unauthorized", out);
  }, []);

  if (!authed) return <LoginPage onDone={() => setAuthed(true)} />;

  return (
    <AppProvider>
      <Shell />
    </AppProvider>
  );
}