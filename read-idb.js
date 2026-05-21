const request = indexedDB.open("connect-app-db");

request.onsuccess = (event) => {
  const db = event.target.result;
  // 1. Start a transaction in readonly mode
  const transaction = db.transaction(["book-cache"], "readonly");
  // 2. Get the object store
  const store = transaction.objectStore("book-cache");
  
  // 3. Read a specific record by its key (e.g., "123")
  const getRequest = store.getAll();

  getRequest.onsuccess = (e) => {
    console.save(e.target.result, "pantone-connect-book-cache");
  };
};
