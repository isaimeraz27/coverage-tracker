import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter, Routes, Route, Navigate } from "react-router-dom";
import "./index.css";
import { AuthProvider, RequireAuth } from "./auth";
import { Login } from "./pages/Login";
import { SetupAdmin } from "./pages/SetupAdmin";
import { Overview } from "./pages/Overview";
import { PersonPage } from "./pages/Person";
import { Settings } from "./pages/Settings";
import { Roles } from "./pages/admin/Roles";
import { Users } from "./pages/admin/Users";
import { Managers } from "./pages/admin/Managers";
import { Machines } from "./pages/admin/Machines";
import { TaxonomyRules } from "./pages/admin/TaxonomyRules";
import { WorkflowTemplates } from "./pages/admin/WorkflowTemplates";
import { EmployeeSetup } from "./pages/EmployeeSetup";
import { AppShell } from "./components/AppShell";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <BrowserRouter>
      <AuthProvider>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route path="/setup-admin" element={<SetupAdmin />} />
          <Route path="/setup" element={<EmployeeSetup />} />
          <Route element={<RequireAuth><AppShell /></RequireAuth>}>
            <Route path="/" element={<Overview />} />
            <Route path="/person/:uid" element={<PersonPage />} />
          </Route>
          <Route element={<RequireAuth admin><AppShell /></RequireAuth>}>
            <Route path="/settings" element={<Settings />} />
            <Route path="/admin/roles" element={<Roles />} />
            <Route path="/admin/users" element={<Users />} />
            <Route path="/admin/managers" element={<Managers />} />
            <Route path="/admin/machines" element={<Machines />} />
            <Route path="/admin/taxonomy-rules" element={<TaxonomyRules />} />
            <Route path="/admin/workflow-templates" element={<WorkflowTemplates />} />
          </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </AuthProvider>
    </BrowserRouter>
  </React.StrictMode>
);
