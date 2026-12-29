(function () {
        var retry = document.querySelector('[data-boot-retry]');
        if (!retry) return;
        retry.addEventListener('click', function () { location.reload(); });
        function showRetry(message) {
          var screen = document.querySelector('[data-boot-screen]');
          if (!screen) return;
          screen.querySelector('[data-boot-message]').textContent = message;
          screen.querySelector('[data-boot-retry]').hidden = false;
        }
        window.addEventListener('error', function () { showRetry('页面加载中断，请重新打开。'); }, true);
        window.addEventListener('unhandledrejection', function () { showRetry('页面加载中断，请重新打开。'); });
        setTimeout(function () { showRetry('连接较慢，请稍候或重新打开。'); }, 15000);
      })();
