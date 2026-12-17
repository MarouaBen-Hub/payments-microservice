
const BACKEND_MODE = {
  AUTH: "mock",
  CATALOG: "mock",
  INVENTORY: "mock",
  // Payments REST doit pouvoir lire et mettre à jour les commandes côté serveur.
  ORDERS: "rest",
  PAYMENTS: "rest",
  SHIPPING: "mock",
};

const API_URLS = {
  AUTH: "http://localhost:8081",
  CATALOG: "http://localhost:8082",
  INVENTORY: "http://localhost:8083",
  // En v9, le navigateur passe par Spring Cloud Gateway.
  ORDERS: "http://localhost:8080",
  PAYMENTS: "http://localhost:8080",
  SHIPPING: "http://localhost:8086",
};

export { BACKEND_MODE, API_URLS };
