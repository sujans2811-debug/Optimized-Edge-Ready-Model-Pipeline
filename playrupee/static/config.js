// Where the Python server that runs the model is.
// Pages served by playrupee/server.py itself (laptop, phone app, --lan) use their own address.
// The copy hosted on Vercel reaches the model through a tunnel to the computer that runs it.
window.PLAYRUPEE_API = location.hostname.endsWith(".vercel.app")
  ? "https://retiree-crux-decent.ngrok-free.dev"  // ngrok address of the PC running the model
  : "";
