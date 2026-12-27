import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { AuthProvider } from "react-oidc-context";
import App from "./App";
import "./index.css";

// Sign-in happens on Cognito's own page. This app never sees the password.
createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <AuthProvider
      authority={import.meta.env.VITE_COGNITO_ISSUER}
      client_id={import.meta.env.VITE_COGNITO_CLIENT_ID}
      redirect_uri={window.location.origin}
      scope="openid"
      onSigninCallback={() => window.history.replaceState({}, "", "/")}
    >
      <App />
    </AuthProvider>
  </StrictMode>,
);
