import { Navigate, NavLink, Route, Routes } from 'react-router-dom';
import { useAuth } from './auth/AuthContext.jsx';
import LoginScreen from './screens/LoginScreen.jsx';
import MyReportsScreen from './screens/MyReportsScreen.jsx';
import NewIncidentScreen from './screens/NewIncidentScreen.jsx';
import RoundProgressScreen from './screens/RoundProgressScreen.jsx';
import ScanScreen from './screens/ScanScreen.jsx';
import SupervisorDashboardScreen from './screens/SupervisorDashboardScreen.jsx';

export function RequireAuth({ children }) {
  const { user, ready } = useAuth();
  if (!ready) return <div className="centered">loading…</div>;
  if (!user) return <Navigate to="/login" replace />;
  return children;
}

function GuardNav() {
  return (
    <nav className="nav">
      <NavLink to="/">Scan</NavLink>
      <NavLink to="/round">Progress</NavLink>
      <NavLink to="/incident/new">Report</NavLink>
      <NavLink to="/reports">My reports</NavLink>
    </nav>
  );
}

function Home() {
  const { user } = useAuth();
  if (user && (user.role === 'supervisor' || user.role === 'admin')) {
    return <SupervisorDashboardScreen />;
  }
  return (
    <>
      <ScanScreen />
      <GuardNav />
    </>
  );
}

export default function App() {
  return (
    <div className="app-shell">
      <Routes>
        <Route path="/login" element={<LoginScreen />} />
        <Route
          path="/"
          element={
            <RequireAuth>
              <Home />
            </RequireAuth>
          }
        />
        <Route
          path="/round"
          element={
            <RequireAuth>
              <>
                <RoundProgressScreen />
                <GuardNav />
              </>
            </RequireAuth>
          }
        />
        <Route
          path="/incident/new"
          element={
            <RequireAuth>
              <>
                <NewIncidentScreen />
                <GuardNav />
              </>
            </RequireAuth>
          }
        />
        <Route
          path="/reports"
          element={
            <RequireAuth>
              <>
                <MyReportsScreen />
                <GuardNav />
              </>
            </RequireAuth>
          }
        />
        <Route
          path="/dashboard"
          element={
            <RequireAuth>
              <SupervisorDashboardScreen />
            </RequireAuth>
          }
        />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </div>
  );
}
